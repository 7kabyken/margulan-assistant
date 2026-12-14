"""Compute M10 aggregates and produce a source-review sheet from saved runs."""

import argparse
import hashlib
import math
from collections import Counter
from pathlib import Path
from statistics import fmean, median

from run_evaluation import HERE, read_json, write_csv, write_json


def ratio(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def retrieval_metrics(cases, rows, k, config=None, *, candidates=False):
    recalls, reciprocal_ranks, facts = [], [], []
    enough = empty = extras = errors = success = no_gold = 0
    sizes = []
    for row in rows:
        case = cases[row["question_id"]]
        gold = {span["id"] for span in case["reference_spans"]}
        if not gold:
            no_gold += 1
        trace = row.get("retrieval", {})
        if config:
            trace = trace.get(config, {})
        if row.get("error") and not trace:
            errors += 1
        else:
            success += 1
            empty += not trace.get("selected")
            sizes.append(trace.get("context_bytes", 0))
        selected = trace.get("selected", [])
        if candidates:
            unique = {}
            for phase in trace.get("traces", []):
                for hit in phase["candidates"]:
                    unique.setdefault(hit["chunk_id"], hit)
            selected = list(unique.values())
        first = selected[:k]
        extras += sum(not hit["matched_spans"] for hit in first)
        if gold:
            found = {span for hit in first for span in hit["matched_spans"]}
            recalls.append(len(found & gold) / len(gold))
            reciprocal_ranks.append(next((1 / rank for rank, hit in enumerate(first, 1)
                                          if hit["matched_spans"]), 0))
            covered = [bool(set(fact["evidence_ids"]) & found) for fact in case["expected_facts"]]
            facts.extend(covered)
            enough += all(covered)
    return {
        "recall": ratio(sum(recalls), len(recalls)),
        "hit_rate": ratio(sum(r > 0 for r in recalls), len(recalls)),
        "mrr": ratio(sum(reciprocal_ranks), len(recalls)),
        "fact_coverage": ratio(sum(facts), len(facts)),
        "sufficient": ratio(enough, len(recalls)),
        "empty": ratio(empty, success),
        "unmatched_fragments": extras,
        "mean_full_context_text_bytes": fmean(sizes) if sizes else None,
        "no_gold": no_gold,
        "technical_errors_without_trace": errors,
        "scenarios": len(rows),
    }


def review_rows(rows, cases, annotations):
    for row in rows:
        case = cases[row["question_id"]]
        answer = row.get("answer", {})
        annotation = annotations.get(row["question_id"], {})
        evidence = {item["id"]: item for item in answer.get("evidence", [])}
        sources = {item["chunk_id"]: item for item in answer.get("sources", [])}
        groups = [*(("claim", x) for x in answer.get("claims", [])),
                  *(("step", x) for x in answer.get("action_plan", []))]
        claims, links = [], []
        for index, (kind, item) in enumerate(groups, 1):
            relevant = []
            for evidence_id in item["evidence_ids"]:
                citation = evidence.get(evidence_id, {})
                source = sources.get(citation.get("chunk_id"), {})
                ordinal = len(links) + 1
                support = annotation.get("links")
                if isinstance(support, list):
                    support = ordinal in support
                elif support == "all":
                    support = True
                link = {"item": index, "link": ordinal, "evidence_id": evidence_id,
                        "valid_id": bool(citation and source and citation.get("known_chunk", True)),
                        "exact_quote": citation.get("exact_quote"),
                        "semantic_support": support, "source_id": source.get("source_id"),
                        "url": source.get("url"), "quote": citation.get("quote")}
                relevant.append(link)
                links.append(link)
            claims.append({"type": kind, "item": item, "cover": any(link_ok(link) for link in relevant)})
        if row.get("error"):
            correct = False
        elif annotation:
            correct = (answer["status"] in case["expected_statuses"] and annotation["rubric"]
                       and all(claim["cover"] for claim in claims))
        else:
            correct = None
        yield {
            "question_id": case["question_id"], "split": case["split"], "category": case["category"],
            "question": case["question"], "history": case["history"],
            "expected_status": case["expected_statuses"][0], "expected_facts": case["expected_facts"],
            "conditions": case["necessary_conditions"], "missing": case["missing_information"],
            "reference_spans": case["reference_spans"], "actual_status": answer.get("status"),
            "answer": answer.get("answer"), "claims_and_steps": claims, "citation_links": links,
            "rubric_satisfied": annotation.get("rubric"), "correct": correct,
            "technical_error": row.get("error"), "diagnosis": annotation.get("diagnosis"),
            "review_notes": annotation.get("note"), "reviewer": "Codex" if annotation else None,
            "human_review": "pending",
        }


def link_ok(link):
    return bool(link["valid_id"] and link["exact_quote"] and link["semantic_support"])


def performance(rows):
    attempts = sum(sum(row.get("http_attempts", {}).values()) for row in rows)
    statuses = Counter()
    for row in rows:
        statuses.update(row.get("http_statuses", {}))
    seconds = sorted(row["latency_ms"] / 1000 for row in rows if row.get("latency_ms") is not None)
    return {
        "latency_n": len(seconds),
        "median_s": median(seconds) if seconds else None,
        "mean_s": fmean(seconds) if seconds else None,
        "p95_s": seconds[math.ceil(.95 * len(seconds)) - 1] if seconds else None,
        "min_s": min(seconds) if seconds else None,
        "max_s": max(seconds) if seconds else None,
        "http_attempts": attempts, "mean_http_attempts": ratio(attempts, len(rows)),
        "http_429": statuses["429"], "http_503": statuses["503"], "http_statuses": dict(statuses),
        "retries": sum(r.get("retries", 0) for r in rows),
        "scenarios_with_unknown_retries": sum("retries" not in r for r in rows),
        "technical_errors": ratio(sum(bool(r.get("error")) for r in rows), len(rows)),
    }


def quality(review, rows):
    answerable = [r for r in review if r["expected_status"] != "insufficient_context"]
    abstention = [r for r in review if r["expected_status"] == "insufficient_context"]
    partial = [r for r in review if r["expected_status"] == "partial_answer"]
    links = [link for row in review for link in row["citation_links"]]
    claims = [claim for row in review for claim in row["claims_and_steps"]]
    unsupported_ids = sum(not link["valid_id"] for link in links)
    pending = sum(row["correct"] is None for row in review)
    supported = sum(claim["cover"] for claim in claims)
    return {
        "reviewed_scenarios": len(review) - pending,
        "pending_source_review": pending,
        "correctness": ratio(sum(r["correct"] is True for r in answerable), len(answerable)) if not pending else None,
        "citation_accuracy": ratio(sum(link_ok(link) for link in links), len(links)) if not pending else None,
        "exact_citation": ratio(sum(bool(link["exact_quote"]) for link in links), len(links)),
        "evidence_exists": ratio(sum(link["valid_id"] for link in links), len(links)),
        "evidence_coverage": ratio(supported, len(claims)) if not pending else None,
        "invalid_citation_ids": ratio(unsupported_ids, len(links)),
        "unsupported_items": len(claims) - supported if not pending else None,
        "abstention": ratio(sum(r["correct"] is True for r in abstention), len(abstention)) if not pending else None,
        "correct_partial": ratio(sum(r["correct"] is True for r in partial), len(partial)) if not pending else None,
        "technical_errors": dict(Counter(r["error"] for r in rows if r.get("error"))),
        "rejected_outputs": dict(Counter(e for r in rows for e in r.get("rejected_outputs", []))),
    }


def run_data(path, dataset):
    manifest = read_json(path / "manifest.json")
    frozen = manifest["frozen"]
    if hashlib.sha256(dataset.read_bytes()).hexdigest() != frozen["dataset_sha256"]:
        raise SystemExit(f"Dataset changed since {path.name}")
    rows = read_json(path / "results.json")
    return frozen, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=HERE / "results/raw")
    parser.add_argument("--annotations", type=Path, default=HERE / "answer_annotations.json")
    args = parser.parse_args()
    dataset_file = HERE / "dataset.json"
    cases = {case["question_id"]: case for case in read_json(dataset_file)["questions"]}
    annotations = read_json(args.annotations) if args.annotations.exists() else {}
    calibration_path = args.raw / "development-retrieval"
    calibration, rows = run_data(calibration_path, dataset_file)
    comparison = []
    metrics = {"development_retrieval": {
        "expected": len(calibration["question_ids"]), "performance": performance(rows), "configurations": {},
    }}
    for name, config in calibration["configurations"].items():
        views = {}
        for k in sorted({5, config["context_top_k"]}):
            views[f"context_at_{k}"] = retrieval_metrics(cases, rows, k, name)
            values = views[f"context_at_{k}"]
            scalar = {key: value["value"] if isinstance(value, dict) else value for key, value in values.items()}
            comparison.append({"configuration": name, **config, "cutoff": k, **scalar})
        views["candidate_at_5"] = retrieval_metrics(cases, rows, 5, name, candidates=True)
        metrics["development_retrieval"]["configurations"][name] = views
    write_csv(HERE / "retrieval_comparison.csv", comparison)
    all_reviews = []
    for split, directory in [("development", "development-full"), ("development_recheck", "development-recheck"),
                             ("development_final_check", "development-final-check"),
                             ("holdout", "holdout-full")]:
        path = args.raw / directory
        if not (path / "results.json").exists():
            continue
        frozen, rows = run_data(path, dataset_file)
        statuses = {status: [r for r in rows if r.get("answer", {}).get("status") == status]
                    for status in ("answered", "partial_answer", "insufficient_context", "conflicting_sources")}
        review_annotations = annotations.get(split, {}) if split.startswith("development_") else annotations
        reviews = [{**row, "run": directory} for row in review_rows(rows, cases, review_annotations)]
        all_reviews.extend(reviews)
        metrics[split] = {
            "expected": len(frozen["question_ids"]), "processed": len(rows),
            "configuration": frozen["configurations"], "quality": quality(reviews, rows),
            "retrieval_at_5": retrieval_metrics(cases, rows, 5),
            "performance": {
                "all": performance(rows), **{status: performance(items) for status, items in statuses.items()},
                "substantive_answers": performance(statuses["answered"] + statuses["partial_answer"]),
                "local_refusals": performance([r for r in statuses["insufficient_context"] if not r["http_attempts"]]),
                "other_refusals": performance([r for r in statuses["insufficient_context"] if r["http_attempts"]]),
                "compound": performance([r for r in rows if r["category"] == "compound"]),
                "errors": performance([r for r in rows if r.get("error")]),
            },
        }
        if next(iter(frozen["configurations"].values()))["context_top_k"] == 7:
            metrics[split]["retrieval_at_7"] = retrieval_metrics(cases, rows, 7)
    all_performance = [metrics["development_retrieval"]["performance"], *(
        data["performance"]["all"] for name, data in metrics.items() if name != "development_retrieval")]
    metrics["total_http"] = {key: sum(p[key] for p in all_performance)
                             for key in ("http_attempts", "http_429", "http_503", "retries")}
    write_csv(HERE / "manual_review.csv", all_reviews)
    write_json(HERE / "metrics.json", metrics)


if __name__ == "__main__":
    main()
