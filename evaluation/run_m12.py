"""Run M12 on an isolated corpus with real Gemini and append-only evidence."""

import argparse
import asyncio
import json
from pathlib import Path

from app.core.config import REPO_ROOT, Settings
from app.repositories.documents import DocumentRepository
from app.repositories.vectors import local_vectors
from app.schemas.rag import ChatRequest
from app.services.admission import AdmissionGuard
from app.services.gemini import GeminiError, open_gemini
from app.services.parser import parse_document
from app.services.retrieval import Retrieval
from run_evaluation import (
    CONFIGS, HERE, AttemptLog, code_manifest, corpus_snapshot, digest, export, normalized,
    now, read_json, run_case, write_json,
)


class StageLog:
    def __init__(self, adapter, log):
        self.adapter = adapter
        self.log = log

    async def embed_query(self, text):
        return await self.adapter.embed_query(text)

    async def generate_structured(self, prompt, schema, *, system_instruction):
        payload = json.loads(prompt)
        try:
            result = await self.adapter.generate_structured(prompt, schema, system_instruction=system_instruction)
        except GeminiError as error:
            self.log.append({"event": "stage_error", "stage": schema.__name__, "error": error.code,
                             "issue": error.output_issue, "input": payload})
            raise
        self.log.append({"event": "stage", "stage": schema.__name__, "input": payload,
                         "output": result.model_dump(mode="json")})
        return result


def read_cases(suite, registry):
    baseline = read_json(HERE / "dataset.json")["questions"]
    cases_path = HERE / f"m12_{suite}.json"
    cases = read_json(cases_path)["questions"]
    old = {case["question_id"]: case for case in baseline}
    if suite == "targeted":
        cases = [dict(old[case["baseline_id"]], **case) if "baseline_id" in case else case for case in cases]
    elif len(cases) < 15 or {normalized(case["question"]) for case in cases} & {
        normalized(case["question"]) for case in baseline
    }:
        raise ValueError("Control suite must have at least 15 questions distinct from M10")
    if len({case["question_id"] for case in cases}) != len(cases):
        raise ValueError("Duplicate scenario ID")
    documents = {}
    for case in cases:
        ChatRequest(question=case["question"], history=case["history"])
        for span in case["reference_spans"]:
            sid = span["source_id"]
            source = registry[sid]
            if sid not in documents:
                path = REPO_ROOT / source["local_path"]
                if digest(path) != source["sha256"] or not source["indexed"]:
                    raise ValueError(f"Inactive or changed source {sid}")
                documents[sid] = normalized(parse_document(path.read_bytes(), source["local_format"]).text)
            if span["sha256"] != source["sha256"] or normalized(span["quote"]) not in documents[sid]:
                raise ValueError(f"Invalid reference span {case['question_id']}/{span['id']}")
    return cases_path, cases


async def run(args):
    settings = Settings()
    snapshot = args.snapshot.resolve(strict=True)
    paths = {name: (snapshot / suffix).resolve(strict=True) for name, suffix in (
        ("database_path", "margulan.db"), ("qdrant_path", "qdrant"),
        ("documents_path", "raw"), ("processed_path", "processed"),
    )}
    for key, path in paths.items():
        working = getattr(settings, key).resolve()
        if working == path or working.is_relative_to(path) or path.is_relative_to(working):
            raise ValueError(f"Snapshot overlaps working {key}")
    settings = settings.model_copy(update=paths)
    registry_path = REPO_ROOT / "data/sources.json"
    registry = {row["id"]: row for row in read_json(registry_path)["sources"]}
    cases_path, cases = read_cases(args.suite, registry)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    log = AttemptLog()
    guard = AdmissionGuard(REPO_ROOT, settings.max_upload_size_mb * 1024**2)
    async with local_vectors(settings) as vectors, open_gemini(
        settings, event_hooks={"request": [log.request], "response": [log.response]},
    ) as adapter:
        if vectors is None or adapter is None:
            raise RuntimeError("Working snapshot or configured Gemini key unavailable")
        retrieval = Retrieval(settings, DocumentRepository(settings.database_path), vectors, guard)
        active, corpus, points = await corpus_snapshot(retrieval, settings, registry)
        configurations = {"A": CONFIGS["A"]}
        write_json(output / "manifest.json", {
            "started_at": now(), "suite": args.suite, "base_head": args.base_head, "file_sha256": code_manifest(),
            "runner_sha256": digest(Path(__file__)), "dataset_sha256": digest(cases_path),
            "m10_dataset_sha256": digest(HERE / "dataset.json"), "registry_sha256": digest(registry_path),
            "documents": corpus, "point_count": len(points), "scenario_ids": [case["question_id"] for case in cases],
            "configuration": CONFIGS["A"].model_dump(), "pause_seconds": args.pause,
            "generation_model": settings.gemini_generation_model,
            "embedding_model": settings.gemini_embedding_model, "dimensions": settings.gemini_embedding_dimensions,
        })
        results = []
        for case in cases:
            qid = case["question_id"]
            log.path = output / f"{qid}.jsonl"
            log.append({"event": "scenario_started"})
            row = await run_case(case, settings, retrieval, StageLog(adapter, log), configurations,
                                 "full", active, points, None)
            write_json(output / f"{qid}.json", row)
            results.append(row)
            export(output, results)
            print(qid, row.get("error") or row["answer"]["status"],
                  f"{row['latency_ms'] / 1000:.2f}s", sum(row["http_attempts"].values()), flush=True)
            if len(results) < len(cases):
                await asyncio.sleep(max(args.pause, 30) if row.get("error") == "rate_limited" else args.pause)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("targeted", "control"))
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base-head", required=True)
    parser.add_argument("--pause", type=float, default=6)
    asyncio.run(run(parser.parse_args()))
