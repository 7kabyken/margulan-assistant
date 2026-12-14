from run_evaluation import existing_rows, match_spans, write_json
from score_evaluation import retrieval_metrics, review_rows


def test_span_matching_requires_text_and_source():
    spans = [{"id": "a", "source_id": "source", "page": 3, "quote": "Два условия"}]
    assert match_spans("source", "ДВА\n  условия.", 2, 3, spans) == ["a"]
    assert match_spans("source", "Условие", 3, 3, spans) == []
    assert match_spans("other", "Два условия.", 2, 3, spans) == []
    assert match_spans("source", "Два условия.", 4, 4, spans) == []


def test_compound_coverage_and_no_gold_denominator():
    cases = {
        "compound": {"reference_spans": [{"id": "a"}, {"id": "b"}],
                     "expected_facts": [{"evidence_ids": ["a"]}, {"evidence_ids": ["b"]}]},
        "outside": {"reference_spans": [], "expected_facts": []},
    }
    rows = [
        {"question_id": "compound", "retrieval": {"selected": [
            *[{"matched_spans": []}] * 4, {"matched_spans": ["a"]}, {"matched_spans": ["b"]},
        ]}},
        {"question_id": "outside", "retrieval": {"selected": []}},
    ]
    at_five = retrieval_metrics(cases, rows, 5)
    assert at_five["recall"] == {"numerator": .5, "denominator": 1, "value": .5}
    assert at_five["mrr"]["value"] == .2
    assert at_five["sufficient"]["numerator"] == 0
    assert at_five["no_gold"] == 1
    at_seven = retrieval_metrics(cases, rows, 7)
    assert at_seven["sufficient"]["numerator"] == 1
    assert at_seven["fact_coverage"]["numerator"] == 2


def test_interrupted_holdout_is_preserved_and_counted(tmp_path):
    cases = [{"question_id": "M10-26", "category": "direct"},
             {"question_id": "M10-27", "category": "direct"}]
    write_json(tmp_path / "M10-26.json", {"question_id": "M10-26", "answer": {"status": "answered"}})
    (tmp_path / "M10-27.jsonl").write_text(
        '{"event":"attempt","operation":"embedContent"}\n{"event":"response","status":429}\n',
        encoding="utf-8",
    )
    rows = existing_rows(cases, tmp_path)
    assert rows[0]["answer"]["status"] == "answered"
    assert rows[1]["error"] == "interrupted_in_flight"
    assert rows[1]["http_attempts"] == {"embedContent": 1}
    reopened = existing_rows(cases, tmp_path)
    assert reopened[0] == rows[0]
    assert reopened[1]["http_statuses"] == {"429": 1}
    assert reopened[1]["error"] == rows[1]["error"]


def test_exact_citation_without_semantic_support_does_not_pass():
    case = {"question_id": "case", "split": "holdout", "category": "direct", "question": "Question",
            "history": [], "expected_statuses": ["answered"], "expected_facts": [],
            "necessary_conditions": [], "missing_information": [], "reference_spans": []}
    answer = {"status": "answered", "claims": [{"text": "Other claim", "evidence_ids": ["ev"]}],
              "evidence": [{"id": "ev", "chunk_id": "chunk", "exact_quote": True}],
              "sources": [{"chunk_id": "chunk"}]}
    rows = [{"question_id": "case", "answer": answer, "semantic_check": "passed"}]
    review = next(review_rows(rows, {"case": case}, {"case": {"links": [], "rubric": True}}))
    assert review["citation_links"][0]["exact_quote"]
    assert review["citation_links"][0]["valid_id"]
    assert not review["claims_and_steps"][0]["cover"]
    assert review["correct"] is False
