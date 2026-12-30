"""اختبارات eval.py على بيانات صغيرة نصنعها بأيدينا، فنعرف الجواب الصحيح مسبقًا."""

import json

import pytest

from eval import EvalError, compare, load_results, score

KEY = {
    "T-1": {"language": "en", "category": "network", "impact": "individual",
            "urgency": "high", "priority": "P3", "contains_pii": False, "missing_info": []},
    "T-2": {"language": "ar", "category": "account", "impact": "team",
            "urgency": "low", "priority": "P4", "contains_pii": True,
            "missing_info": ["callback number"]},
}


def row(tid, **changes):
    """نتيجة تطابق مفتاح الإجابات، مع تغيير ما نريد أن نختبره."""
    r = {"ticket_id": tid, "model": "m", "prompt_version": "v1", "prompt_sha": "abc",
         "confidence": 0.9, **KEY[tid]}
    r.update(changes)
    return r


def test_perfect_results_score_full_marks():
    card = score({"T-1": row("T-1"), "T-2": row("T-2")}, KEY)
    assert all(f["correct"] == 2 for f in card["fields"].values())
    assert card["mismatches"] == []


def test_each_field_is_scored_separately():
    card = score({"T-1": row("T-1", category="email"), "T-2": row("T-2")}, KEY)
    assert card["fields"]["category"]["correct"] == 1
    assert card["fields"]["urgency"]["correct"] == 2          # خطأ الفئة لا يمسّ غيرها
    assert card["mismatches"] == [{"ticket_id": "T-1", "field": "category",
                                   "expected": "network", "got": "email"}]


def test_missing_pii_is_caught():
    card = score({"T-1": row("T-1"), "T-2": row("T-2", contains_pii=False)}, KEY)
    assert card["fields"]["contains_pii"]["correct"] == 1


def test_missing_info_scored_as_asked_or_not_not_by_wording():
    # كلمات مختلفة عن المفتاح، لكنه طلب معلومات حين وجب: صحيح
    ok = score({"T-1": row("T-1"), "T-2": row("T-2", missing_info=["phone"])}, KEY)
    assert ok["fields"]["missing_info_flag"]["correct"] == 2
    # لم يطلب شيئًا حين وجب: خطأ
    bad = score({"T-1": row("T-1"), "T-2": row("T-2", missing_info=[])}, KEY)
    assert bad["fields"]["missing_info_flag"]["correct"] == 1


def test_ticket_without_result_counts_as_wrong_not_skipped():
    card = score({"T-1": row("T-1")}, KEY)
    assert card["missing_results"] == ["T-2"]
    assert card["fields"]["category"] == {"correct": 1, "total": 2, "accuracy": 0.5}


def test_confidence_split_by_right_and_wrong_category():
    card = score({"T-1": row("T-1", confidence=1.0),
                  "T-2": row("T-2", category="other", confidence=0.2)}, KEY)
    assert card["confidence"] == {"mean_when_category_right": 1.0,
                                  "mean_when_category_wrong": 0.2}


def test_compare_lists_fixed_and_regressed():
    v1 = score({"T-1": row("T-1", category="email"), "T-2": row("T-2")}, KEY)
    v2 = score({"T-1": row("T-1"), "T-2": row("T-2", urgency="high")}, KEY)
    diff = compare(v1, v2)
    assert diff["fixed"] == [("T-1", "category")]
    assert diff["regressed"] == [("T-2", "urgency")]
    assert diff["deltas"]["category"] == 1 and diff["deltas"]["urgency"] == -1


def test_results_file_mixing_setups_is_rejected(tmp_path):
    path = tmp_path / "triage_v1.jsonl"
    path.write_text(json.dumps(row("T-1")) + "\n" +
                    json.dumps(row("T-2", model="other-model")) + "\n", encoding="utf-8")
    with pytest.raises(EvalError, match="mixes"):
        load_results(path)


def test_missing_results_file_is_a_clear_error(tmp_path):
    with pytest.raises(EvalError, match="triage.py"):
        load_results(tmp_path / "triage_v9.jsonl")
