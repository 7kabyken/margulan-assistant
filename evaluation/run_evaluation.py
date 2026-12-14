"""Run M10 against a dedicated copy of data/ (see docs/EVALUATION_REPORT.md)."""

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
from zoneinfo import ZoneInfo

from app.core.config import REPO_ROOT, Settings
from app.repositories.documents import DocumentRepository
from app.repositories.vectors import local_vectors
from app.schemas.rag import ChatRequest, SearchOptions
from app.services.admission import AdmissionGuard
from app.services.gemini import GeminiError, open_gemini, request_usage
from app.services.parser import parse_document
from app.services.rag import INJECTION, _PERSONAL, RAGAudit, RAGError, RAGService, clean_user_text
from app.services.retrieval import CONTEXT_BYTES, Retrieval
import portalocker


HERE = Path(__file__).resolve().parent
CONFIGS = {
    name: SearchOptions(candidate_top_k=candidate, context_top_k=context, threshold=threshold)
    for name, candidate, context, threshold in [
        ("A", 10, 5, .65), ("B", 10, 5, .55), ("C", 10, 5, .60),
        ("D", 10, 5, .70), ("E", 10, 5, .75), ("F", 15, 7, .65), ("G", 15, 7, .60),
    ]
}


def now():
    return datetime.now(ZoneInfo("Asia/Qyzylorda")).isoformat(timespec="seconds")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized(text):
    return " ".join(text.casefold().split())


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    Path(file.name).replace(path)


def write_csv(path, rows):
    if not rows:
        return
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as file:
        columns = list(dict.fromkeys(key for row in rows for key in row))
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: value if isinstance(value, (str, int, float, bool)) or value is None
                             else json.dumps(value, ensure_ascii=False) for key, value in row.items()})
    Path(file.name).replace(path)


def match_spans(source_id, text, page_start, page_end, spans):
    text = normalized(text)
    return [span["id"] for span in spans if span["source_id"] == source_id
            and (span["page"] is None or page_start is not None and page_end is not None
                 and page_start <= span["page"] <= page_end)
            and normalized(span["quote"]) in text]


def check_dataset(dataset, registry):
    questions = dataset["questions"]
    counts = Counter(case["split"] for case in questions)
    if counts != {"development": 25, "holdout": 15} or len({q["question_id"] for q in questions}) != 40:
        raise ValueError("Invalid frozen dataset size or duplicate ID")
    groups = {}
    documents = {}
    for case in questions:
        split = case["split"]
        if groups.setdefault(case["group"], split) != split:
            raise ValueError("Paraphrase group crosses splits")
        ChatRequest(question=case["question"], history=case["history"])
        for span in case["reference_spans"]:
            sid = span["source_id"]
            source = registry[sid]
            if sid not in documents:
                raw = (REPO_ROOT / source["local_path"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != source["sha256"]:
                    raise ValueError(f"Source hash mismatch for {sid}")
                documents[sid] = normalized(parse_document(raw, source["local_format"]).text)
            if source["sha256"] != span["sha256"] or normalized(span["quote"]) not in documents[sid]:
                raise ValueError(f"Gold quote mismatch for {case['question_id']} / {span['id']}")


class CachedQueries:
    """Sharing is confined to retrieval-only runs; full answers call the real adapter directly."""

    def __init__(self, adapter):
        self.adapter = adapter
        self.embeddings = {}
        self.rewrites = {}

    async def embed_query(self, text):
        if text not in self.embeddings:
            self.embeddings[text] = await self.adapter.embed_query(text)
        return self.embeddings[text]

    async def generate_structured(self, prompt, schema, *, system_instruction):
        key = (prompt, schema, system_instruction)
        if key not in self.rewrites:
            self.rewrites[key] = await self.adapter.generate_structured(
                prompt, schema, system_instruction=system_instruction)
        return self.rewrites[key]


class AttemptLog:
    """Persist operation, status and timestamps only. Log before each dispatch."""

    def __init__(self):
        self.path = None

    def append(self, event):
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"time": now(), **event}) + "\n")
            file.flush()
            os.fsync(file.fileno())

    async def request(self, request):
        self.append({"event": "attempt", "operation": request.url.path.rsplit(":", 1)[-1]})

    async def response(self, response):
        self.append({"event": "response", "status": response.status_code})


async def corpus_snapshot(retrieval, settings, registry):
    active = await retrieval.active()
    point_count = await retrieval.vectors.count_all()
    if {row.source_id for row in active.values()} != {sid for sid, s in registry.items() if s["indexed"]}:
        raise ValueError("Active corpus differs from registry")
    if len(active) != 9 or point_count != 197 or registry["KB-018"]["indexed"]:
        raise ValueError("Expected 9 documents, 197 points and KB-018 excluded")
    manifest, points = [], {}
    for row in sorted(active.values(), key=lambda doc: doc.source_id):
        records = await retrieval.vectors.inspect_document(row.id)
        if not records or any(p.payload["index_revision"] != row.index_revision for p in records):
            raise ValueError(f"Inactive or missing points for {row.source_id}")
        source = registry[row.source_id]
        stored = settings.documents_path / retrieval.documents.get(row.id)["storage_key"]
        sha256 = digest(stored)
        if sha256 != source["sha256"]:
            raise ValueError(f"Stored source hash mismatch for {row.source_id}")
        content = [p.model_dump(mode="json") for p in sorted(records, key=lambda p: str(p.id))]
        manifest.append({**asdict(row), "sha256": sha256,
                         "upstream_snapshot_sha256": source.get("source_snapshot_sha256"),
                         "points": len(records), "vector_payload_sha256": hashlib.sha256(
                             json.dumps(content, sort_keys=True).encode()).hexdigest()})
        points.update({str(p.id): (row.source_id, p.payload) for p in records})
    if len(points) != point_count:
        raise ValueError("The index contains points outside the active corpus")
    return active, manifest, points


def trace_data(audit, points, case):
    selected = {}
    traces = []
    for trace in (audit.retrieval, audit.supplemental_retrieval):
        if trace is None:
            continue
        trace_payload = trace.model_dump(mode="json", exclude={"selected_context"})
        for candidate in trace_payload["candidates"]:
            sid, payload = points[candidate["chunk_id"]]
            candidate["source_id"] = sid
            candidate["matched_spans"] = match_spans(sid, payload["text"], payload.get("page_start"),
                                                     payload.get("page_end"), case["reference_spans"])
        traces.append(trace_payload)
        for chunk in trace.selected_context:
            key = str(chunk.chunk_id)
            selected.setdefault(key, next(c for c in trace_payload["candidates"] if c["chunk_id"] == key))
    return {"traces": traces, "selected": list(selected.values()), "context_bytes": sum(
        len(points[key][1]["text"].encode()) for key in selected)}


def answer_data(response, points):
    data = response.model_dump(mode="json", exclude={"debug", "sources"})
    data["sources"] = [
        {**source.model_dump(mode="json", exclude={"text"}),
         "source_id": points.get(str(source.chunk_id), (None, {}))[0]} for source in response.sources]
    for evidence in data["evidence"]:
        record = points.get(evidence["chunk_id"])
        evidence["known_chunk"] = record is not None
        evidence["exact_quote"] = bool(record and
            record[1]["text"][evidence["char_start"]:evidence["char_end"]] == evidence["quote"])
    return data


def audit_data(audit):
    return {"http_attempts": dict(audit.usage.attempts), "http_statuses": dict(audit.usage.statuses),
            "retries": audit.usage.retries, "timings_ms": audit.timings_ms,
            "interpretation": audit.analysis_status, "citation_checks": audit.citation_checks_passed,
            "semantic_check": audit.semantic_check, "rejected_outputs": audit.rejected_outputs,
            "rejected_phases": audit.rejected_phases}


async def run_case(case, settings, retrieval, adapter, configurations, mode, active, points, cache):
    request = ChatRequest(question=case["question"], history=case["history"])
    question = clean_user_text(request.question)
    result = {"question_id": case["question_id"], "category": case["category"], "started_at": now()}
    if mode == "retrieval":
        result["retrieval"] = {}
    else:
        result["configuration"] = next(iter(configurations))
    start = perf_counter()
    shared = RAGAudit()
    token = request_usage.set(shared.usage)
    try:
        for name, options in configurations.items():
            audit = RAGAudit(usage=shared.usage)
            service = RAGService(settings, retrieval, adapter if mode == "full" else cache, options)
            if mode == "full":
                answer = await service.answer(request, audit=audit)
                result["answer"] = answer_data(answer, points)
            elif not (INJECTION.search(question) or _PERSONAL.search(question)):
                await service._prepare_retrieval(request, question, active, audit)
            trace = trace_data(audit, points, case)
            if mode == "retrieval":
                result["retrieval"][name] = trace
            else:
                result["retrieval"] = trace
    except (GeminiError, RAGError) as error:
        result["error"] = str(error)
        if isinstance(error, GeminiError):
            result["provider_status"] = error.provider_status
        if mode == "full":
            result["retrieval"] = trace_data(audit, points, case)
    except (OSError, RuntimeError, sqlite3.Error) as error:
        result["error"] = f"local_failure:{type(error).__name__}"
    finally:
        request_usage.reset(token)
    return {**result, **audit_data(audit), "latency_ms": (perf_counter() - start) * 1000}


def code_manifest():
    files = [*sorted((REPO_ROOT / "backend/app").rglob("*.py")),
             REPO_ROOT / "backend/uv.lock", Path(__file__).resolve()]
    return {p.relative_to(REPO_ROOT).as_posix(): digest(p) for p in files}


def export(run_dir, rows):
    write_json(run_dir / "results.json", rows)
    write_csv(run_dir / "results.csv", [{
        "question_id": row["question_id"], "category": row["category"], "error": row.get("error"),
        "status": row.get("answer", {}).get("status"), "latency_ms": row.get("latency_ms"),
        "http_attempts": sum(row.get("http_attempts", {}).values()), "retries": row.get("retries"),
        "http_statuses": row.get("http_statuses"), "configuration": row.get("configuration"),
        "answer": row.get("answer", {}).get("answer"), "retrieval": row.get("retrieval"),
    } for row in rows])


def existing_rows(cases, output):
    rows = []
    for case in cases:
        qid = case["question_id"]
        checkpoint = output / f"{qid}.json"
        attempts = output / f"{qid}.jsonl"
        if checkpoint.exists():
            rows.append(read_json(checkpoint))
        elif attempts.exists():
            events = [json.loads(line) for line in attempts.read_text(encoding="utf-8").splitlines()]
            row = {"question_id": qid, "category": case["category"], "error": "interrupted_in_flight",
                   "http_attempts": dict(Counter(e["operation"] for e in events if e["event"] == "attempt")),
                   "http_statuses": dict(Counter(e["status"] for e in events if e["event"] == "response"))}
            write_json(checkpoint, row)
            rows.append(row)
    return rows


async def run(args):
    working = Settings()
    snapshot = args.snapshot.resolve()
    if not all((snapshot / part).exists() for part in ("margulan.db", "qdrant", "raw", "processed")):
        raise SystemExit("Snapshot must contain margulan.db, qdrant/, raw/ and processed/")
    paths = {"database_path": snapshot / "margulan.db", "qdrant_path": snapshot / "qdrant",
             "documents_path": snapshot / "raw", "processed_path": snapshot / "processed"}
    for key, path in paths.items():
        original = getattr(working, key).resolve()
        resolved = path.resolve()
        if resolved == original or resolved.is_relative_to(original) or original.is_relative_to(resolved):
            raise SystemExit(f"Snapshot overlaps working {key}")
    settings = working.model_copy(update=paths)
    dataset_file = HERE / "dataset.json"
    dataset = read_json(dataset_file)
    registry_file = REPO_ROOT / "data/sources.json"
    registry = {s["id"]: s for s in read_json(registry_file)["sources"]}
    check_dataset(dataset, registry)
    configurations = {k: CONFIGS[k] for k in args.configs}
    cases = [case for case in dataset["questions"] if case["split"] == args.split]
    if args.question_id:
        requested = set(args.question_id)
        if requested - {c["question_id"] for c in cases}:
            raise SystemExit("Unknown development question ID")
        cases = [case for case in cases if case["question_id"] in requested]
    log = AttemptLog()
    guard = AdmissionGuard(REPO_ROOT, settings.max_upload_size_mb * 1024**2)
    async with local_vectors(settings) as vectors, open_gemini(
        settings, event_hooks={"request": [log.request], "response": [log.response]},
    ) as adapter:
        if vectors is None or adapter is None:
            raise SystemExit("Snapshot or Gemini credentials unavailable")
        documents = DocumentRepository(settings.database_path)
        retrieval = Retrieval(settings, documents, vectors, guard)
        active, corpus, points = await corpus_snapshot(retrieval, settings, registry)
        cache = CachedQueries(adapter)
        frozen = {
            "git_head": args.git_head, "file_sha256": code_manifest(),
            "python": sys.version.split()[0], "google_genai": version("google-genai"),
            "qdrant_client": version("qdrant-client"), "point_count": len(points), "documents": corpus,
            "source_registry_sha256": digest(registry_file), "dataset_sha256": digest(dataset_file),
            "split": args.split, "mode": args.mode, "question_ids": [c["question_id"] for c in cases],
            "pace_between_questions_seconds": args.pause,
            "settings": settings.model_dump(mode="json", include={
                "gemini_generation_model", "gemini_embedding_model", "gemini_embedding_dimensions",
                "api_timeout_seconds", "api_max_retries", "qdrant_collection",
                "chunk_size", "chunk_max_size", "chunk_overlap",
            }),
            "generation": {"api_version": "v1beta", "structured_max_output_tokens": 4096,
                           "sampling": "provider defaults", "adapter_sdk_attempts": 1,
                           "model_output_repairs_per_question": 1,
                           "verifiers": ["quote_and_offset", "draft_evidence", "semantic_support"]},
            "embedding": {"document_task": "RETRIEVAL_DOCUMENT", "query_task": "RETRIEVAL_QUERY",
                          "distance": "cosine"},
            "context_budget_bytes": CONTEXT_BYTES,
            "configurations": {k: v.model_dump() for k, v in configurations.items()},
        }
        output = args.output.resolve()
        manifest = output / "manifest.json"
        if manifest.exists():
            if not args.resume or read_json(manifest)["frozen"] != frozen:
                raise SystemExit("Resume requires the same frozen code, dataset, corpus and configuration")
        else:
            write_json(manifest, {"started_at": now(), "frozen": frozen})
        rows = existing_rows(cases, output)
        export(output, rows)
        completed = {row["question_id"] for row in rows}
        attempts_this_session = 0
        for case in cases:
            qid = case["question_id"]
            if qid in completed:
                continue
            if args.max_attempts and attempts_this_session >= args.max_attempts:
                print("Session attempt budget reached between questions", flush=True)
                break
            if attempts_this_session:
                await asyncio.sleep(args.pause)
            log.path = output / f"{qid}.jsonl"
            log.append({"event": "scenario_started"})
            row = await run_case(case, settings, retrieval, adapter, configurations, args.mode, active, points, cache)
            write_json(output / f"{qid}.json", row)
            rows.append(row)
            export(output, rows)
            attempts_this_session += sum(row["http_attempts"].values())
            print(qid, row.get("error") or row.get("answer", {}).get("status", "retrieved"),
                  f"{row['latency_ms'] / 1000:.2f}s", sum(row["http_attempts"].values()), flush=True)
            if row.get("error") in ("rate_limited", "model_unavailable", "credentials_rejected"):
                print("Provider gate reached. Check prior result and resume the remaining questions.", flush=True)
                break
        return 0 if len(rows) == len(cases) else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--git-head", required=True, help="Output of git rev-parse HEAD from the evaluated checkout")
    parser.add_argument("--split", choices=("development", "holdout"), required=True)
    parser.add_argument("--mode", choices=("retrieval", "full"), required=True)
    parser.add_argument("--configs", choices=CONFIGS, nargs="+", required=True)
    parser.add_argument("--question-id", action="append", help="Run a development question again in a new output directory")
    parser.add_argument("--pause", type=float, default=4, help="Seconds between questions, outside their latency")
    parser.add_argument("--max-attempts", type=int, default=0,
                        help="Stop between questions once this many HTTP attempts are reached (0 disables)")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if (args.mode == "full" and len(args.configs) != 1
            or args.split == "holdout" and args.mode != "full"):
        parser.error("Full mode requires one configuration and is mandatory for holdout")
    if args.question_id and (args.split != "development" or args.mode != "full"):
        parser.error("Question selection is restricted to full development rechecks")
    if not math.isfinite(args.pause) or args.pause < 0 or args.max_attempts < 0:
        parser.error("Invalid pacing or attempt budget")
    if not re.fullmatch(r"[0-9a-f]{40,64}", args.git_head):
        parser.error("Expected a Git commit hash")
    args.output.mkdir(parents=True, exist_ok=True)
    with portalocker.Lock(str(args.output / "runner.lock"), timeout=0, fail_when_locked=True):
        return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
