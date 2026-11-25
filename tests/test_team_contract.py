"""The Codex result boundary accepts legacy drafts and explicit team decisions."""

import json

import pytest

from app import connectors


LEGACY_RESULT = {
    "summary": "Review TC-7",
    "markdown": "TC-7 matches AC-2 from issue #12.",
    "missing_information": [],
    "evidence": ["issue #12 AC-2", "TC-7"],
}


def read_result(tmp_path, value):
    output = tmp_path / "result.json"
    output.write_text(json.dumps(value), encoding="utf-8")
    return connectors._read_result(output)


def test_legacy_four_field_result_is_preserved_without_inventing_a_decision(tmp_path):
    assert read_result(tmp_path, LEGACY_RESULT) == LEGACY_RESULT


@pytest.mark.parametrize("outcome", [
    "ready", "approve", "revise", "product_bug", "automation_issue", "flaky",
    "infrastructure", "unknown", "requirements",
])
def test_professional_team_decision_survives_result_loading(tmp_path, outcome):
    result = {
        **LEGACY_RESULT,
        "team_decision": {"outcome": outcome, "reason": "issue #12 AC-2 and TC-7 support this finding."},
    }
    assert read_result(tmp_path, result) == result


@pytest.mark.parametrize("decision", [
    None, False, "approve", [], {},
    {"outcome": "approve"},
    {"reason": "AC-2"},
    {"outcome": "route_to_A01", "reason": "AC-2"},
    {"outcome": 1, "reason": "AC-2"},
    {"outcome": ["approve"], "reason": "AC-2"},
    {"outcome": "approve", "reason": None},
    {"outcome": "approve", "reason": ["AC-2"]},
    {"outcome": "approve", "reason": "AC-2", "recipient": "DW-A01"},
])
def test_malformed_decisions_and_model_selected_recipients_are_rejected(tmp_path, decision):
    with pytest.raises(RuntimeError):
        read_result(tmp_path, {**LEGACY_RESULT, "team_decision": decision})


@pytest.mark.parametrize("change", [
    {"extra": "untrusted extension"},
    {"recipient": "DW-A01"},
    {"summary": None},
    {"markdown": {}},
    {"missing_information": "framework"},
    {"missing_information": [False]},
    {"evidence": None},
    {"evidence": [123]},
])
@pytest.mark.parametrize("with_decision", [False, True])
def test_old_and_new_results_keep_the_same_strict_base_contract(tmp_path, change, with_decision):
    result = {**LEGACY_RESULT, **change}
    if with_decision:
        result["team_decision"] = {"outcome": "ready", "reason": "TC-7"}
    with pytest.raises(RuntimeError):
        read_result(tmp_path, result)


@pytest.mark.parametrize("field", ["summary", "markdown", "missing_information", "evidence"])
def test_a_team_decision_cannot_replace_a_required_draft_field(tmp_path, field):
    result = {**LEGACY_RESULT, "team_decision": {"outcome": "ready", "reason": "TC-7"}}
    del result[field]
    with pytest.raises(RuntimeError):
        read_result(tmp_path, result)


def test_decision_reason_is_redacted_with_other_result_text(tmp_path):
    result = {
        **LEGACY_RESULT,
        "team_decision": {"outcome": "unknown", "reason": "Log: password=private-value"},
    }
    loaded = read_result(tmp_path, result)
    assert loaded["team_decision"] == {"outcome": "unknown", "reason": "Log: password=[redacted]"}


def test_codex_schema_requires_a_closed_team_decision_object():
    schema = json.loads(connectors.OUTPUT_SCHEMA.read_text(encoding="utf-8"))
    assert set(schema["required"]) == {
        "summary", "markdown", "missing_information", "evidence", "team_decision",
    }
    assert set(schema["properties"]) == set(schema["required"])
    assert schema["additionalProperties"] is False
    decision = schema["properties"]["team_decision"]
    assert decision["type"] == "object"
    assert decision["additionalProperties"] is False
    assert set(decision["required"]) == {"outcome", "reason"}
    assert set(decision["properties"]) == {"outcome", "reason"}
    assert decision["properties"]["reason"] == {"type": "string"}
    assert decision["properties"]["outcome"] == {
        "type": "string",
        "enum": ["ready", "approve", "revise", "product_bug", "automation_issue", "flaky",
                 "infrastructure", "unknown", "requirements"],
    }
