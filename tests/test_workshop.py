"""Tool contracts, response parsing, and the local review of examples/vulnerable.py."""

from pathlib import Path

import pytest

from checks import scan
from harness import review_file
from parsing import parse_llm_response
from registry import InvokeError, Invoker
from schemas import ContractError, FunctionInput

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "vulnerable.py"


def test_read_file_contract_and_unknown_tool(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    invoker = Invoker(tmp_path)
    assert invoker.invoke("read_file", {"path": "a.py"}) == {"text": "x = 1"}
    with pytest.raises(InvokeError, match="missing path"):
        invoker.invoke("read_file", {})
    with pytest.raises(InvokeError, match="unknown tool"):
        invoker.invoke("delete_file", {})


def test_descriptions_name_when_and_both_contracts():
    described = {item.name: item for item in Invoker(ROOT).descriptions()}
    for name in ("read_file", "write_file", "edit_file", "search", "run_command"):
        item = described[name]
        assert item.about and item.when
        assert item.input_contract["required"]
        assert item.output_contract["required"]


def test_parse_rejects_malformed_and_lines_outside_the_function():
    function = FunctionInput("def lookup(user_id):\n    return user_id", (1, 2))
    with pytest.raises(ContractError, match="no JSON"):
        parse_llm_response("not json", function)
    with pytest.raises(ContractError, match="vulnerability"):
        parse_llm_response('{"findings": [{"vulnerability": "sqli", "line_numbers": [2]}]}', function)
    with pytest.raises(ContractError, match="not lines"):
        parse_llm_response('{"findings": [{"vulnerability": "CWE-89", "line_numbers": [9]}]}', function)
    found = parse_llm_response('{"findings": [{"vulnerability": "CWE-89", "line_numbers": [2]}]}', function)
    assert found[0].vulnerability == "CWE-89"


def test_sample_file_reports_every_planted_bug():
    review = review_file(SAMPLE, use_model=False)
    kinds = {finding.vulnerability for finding in review.findings}
    assert {"CWE-89", "CWE-22", "CWE-502", "CWE-798", "CWE-532", "CWE-367", "CWE-362", "CWE-306", "CWE-1427"} <= kinds
    sql = [finding for finding in scan(SAMPLE.read_text(encoding="utf-8")) if finding.vulnerability == "CWE-89"]
    assert [finding.line_numbers for finding in sql] == [(10,)]


def test_scan_ignores_a_safe_yaml_loader():
    source = "import yaml\ndef load(raw):\n    return yaml.load(raw, Loader=yaml.SafeLoader)\n"
    assert scan(source) == []
