"""Tests use trusted references only. Model-derived text is parsed and compared as data."""
import ast
import inspect
import json
from pathlib import Path

from benchmark_v2.run import LIMITS, grade
from ira.policy import validate

HERE = Path(__file__).resolve().parents[1] / "benchmark_v2"


def prefix(label):
    return label.removeprefix("draft-")


def section(label):
    return label.partition("/")[0]


def spaces(label):
    return label.replace("_", " ")


def test_trusted_reference_examples_and_oracle_identity():
    oracle = json.loads((HERE / "oracle.json").read_text(encoding="utf-8"))
    for reference in (prefix, section, spaces):
        case = oracle[reference.__name__]
        expr = ast.parse(inspect.getsource(reference)).body[0].body[0].value
        assert ast.dump(expr) == ast.dump(ast.parse(case["expression"], mode="eval").body)
        for value, expected in case["examples"]:
            assert reference(value) == expected


def test_saved_policy_valid_diff_and_static_equivalence():
    report = json.loads((HERE / "observed.json").read_text(encoding="utf-8"))
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    assert {row["case"] for row in report["rows"]} == set(cases)
    for row in report["rows"]:
        assert row["model_record"]["actual_prompt_version"] == "ira.ollama.blind.v2"
        if row["policy_valid"]:
            patch = validate(row["diff"], "src/labels.py", cases[row["case"]]["source"].encode(), LIMITS)
            assert patch.new_content.decode() == row["candidate_source"]
            assert patch.new_content_sha256 == row["candidate_sha256"]
            assert patch.patch_sha256 == row["patch_sha256"]
    assert grade(json.loads(json.dumps(report))) == report
