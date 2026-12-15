"""schemas.py: the function input and the vulnerability output reject bad JSON."""

import json

import pytest

from schemas import SEARCH, SEARCH_FINDING, ContractError, FunctionInput, VulnerabilityOutput, detect_bugs


def test_search_json_blocks_match_the_contracts():
    assert json.loads(SEARCH.json_block()) == {
        "function": SEARCH.function,
        "line_numbers": [65, 66, 67, 68, 69, 70, 71],
    }
    assert json.loads(SEARCH_FINDING.json_block()) == {
        "vulnerability": "CWE-89",
        "line_numbers": [69],
    }
    assert SEARCH_FINDING.name.startswith("Improper Neutralization")
    assert detect_bugs(SEARCH, SEARCH_FINDING) == []


def test_input_line_numbers_must_cover_every_source_line():
    with pytest.raises(ContractError, match="2 line numbers for 1 source line"):
        FunctionInput.from_json({"function": "def search():", "line_numbers": [65, 66]})


def test_output_rejects_an_unknown_vulnerability():
    with pytest.raises(ContractError, match="vulnerability"):
        VulnerabilityOutput.from_json({"vulnerability": "sqli", "line_numbers": [69]})


def test_detect_bugs_flags_lines_outside_the_function():
    finding = {"vulnerability": "CWE-22", "line_numbers": [69, 80]}
    bugs = detect_bugs(SEARCH.json_block(), json.dumps(finding))
    assert bugs == ["output line_numbers [80] are not lines of the function [65, 66, 67, 68, 69, 70, 71]"]


def test_detect_bugs_reports_a_broken_contract_and_stops_the_comparison():
    bugs = detect_bugs({"function": "def search():", "line_numbers": []}, {"line_numbers": [1]})
    assert any(bug.startswith("input ") for bug in bugs)
    assert any(bug.startswith("output ") for bug in bugs)
    assert not any("are not lines" in bug for bug in bugs)


def test_duplicate_line_numbers_are_rejected():
    with pytest.raises(ContractError, match="unique and in ascending order"):
        VulnerabilityOutput.from_json({"vulnerability": "CWE-89", "line_numbers": [69, 69]})
