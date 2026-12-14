"""Score a frozen M12 control run against the saved Codex review."""

import argparse
from pathlib import Path

from run_evaluation import HERE, digest, read_json, write_csv, write_json
from score_evaluation import performance, quality, retrieval_metrics, review_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--metrics", type=Path, required=True)
    parser.add_argument("--review-sheet", type=Path, required=True)
    args = parser.parse_args()
    dataset_path = HERE / "m12_control.json"
    results_path = args.run / "results.json"
    manifest = read_json(args.run / "manifest.json")
    annotations = read_json(HERE / "m12_annotations.json")
    if (manifest["suite"] != "control" or manifest["dataset_sha256"] != digest(dataset_path)
            or annotations["raw_sha256"] != digest(results_path) or annotations["reviewer"] != "Codex"):
        raise SystemExit("Results, control dataset and author annotations must belong to the frozen M12 run")
    cases = {case["question_id"]: case for case in read_json(dataset_path)["questions"]}
    rows = read_json(results_path)
    if list(cases) != manifest["scenario_ids"] or list(cases) != [row["question_id"] for row in rows]:
        raise SystemExit("Control run is incomplete or differs from the freeze")
    if set(cases) != set(annotations["cases"]):
        raise SystemExit("Author annotations are incomplete")
    reviews = list(review_rows(rows, cases, annotations["cases"]))
    substantive = [row for row in rows if row.get("answer", {}).get("status") in ("answered", "partial_answer")]
    write_csv(args.review_sheet, [{**row, "human_decision": "", "human_notes": ""} for row in reviews])
    write_json(args.metrics, {
        "suite": "M12 control",
        "dataset_sha256": manifest["dataset_sha256"],
        "results_sha256": annotations["raw_sha256"],
        "reviewer": annotations["reviewer"],
        "human_review": "pending",
        "quality": quality(reviews, rows),
        "retrieval_at_5": retrieval_metrics(cases, rows, 5),
        "performance": {"all": performance(rows), "substantive_answers": performance(substantive)},
    })


if __name__ == "__main__":
    main()
