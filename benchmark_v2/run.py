"""Gather bounded local proposals as inert data; evaluate with separate oracle matching."""
import argparse
import ast
import hashlib
import json
from pathlib import Path

from ira.adapters import AdapterError
from ira.models import Limits, LocalAdapterSpec, SchemaError, parse_response
from ira.ollama_adapter import OllamaAdapter
from ira.policy import PolicyViolation, validate
from ira.prescreen import prescreen
from ira.prompt import build_prompt

ROOT = Path(__file__).resolve().parent
FREEZE = "af3b800ef6c1339c211b8ccab0bbacfc30fc4429"
MODEL = LocalAdapterSpec(kind="local_model", model="qwen3:4b",
    model_digest="359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7", timeout_s=240)
LIMITS = Limits(max_response_bytes=8192, max_patch_bytes=2048, max_hunks=1, max_added_lines=1,
                max_removed_lines=1, max_changed_lines=2)


def frozen_json(name):
    # Verify the frozen bytes even in a shallow CI checkout.
    expected = {'cases.json': '05903d5c7c658b3fe4b2c4b1313f2cee2d1fa7a12255fd78cbea789c4b99b8b2', 'oracle.json': 'ce1f5d1de1575da72326aaa90ae13262125f0d58b8996aa2ca8d8ed699c392a4'}
    raw = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != expected[name]:
        raise ValueError("frozen fixture checksum mismatch")
    return json.loads(raw)


def collect():
    cases = frozen_json("cases.json")
    rows = []
    for name, case in cases.items():
        source = case["source"].encode()
        path = "src/labels.py"
        prompt = build_prompt(base_commit=FREEZE, path=path, issue_title=name, issue_body=case["issue"],
                              source=source, limits=LIMITS.model_dump())
        adapter = OllamaAdapter(MODEL, blind=True)
        row = {"case": name, "policy_valid": False, "source_sha256": hashlib.sha256(source).hexdigest()}
        try:
            raw = adapter.propose(prompt, LIMITS.max_response_bytes)
            proposal = parse_response(raw, LIMITS.max_response_bytes)
            if proposal.base_commit != FREEZE:
                raise ValueError("base revision differs")
            patch = validate(proposal.diff, path, source, LIMITS)
            row.update(diff=proposal.diff, candidate_source=patch.new_content.decode(),
                       patch_sha256=patch.patch_sha256, candidate_sha256=patch.new_content_sha256,
                       policy_valid=prescreen(patch.new_content)["passed"])
        except (AdapterError, SchemaError, PolicyViolation, ValueError) as exc:
            row["error"] = str(exc)
        row["model_record"] = adapter.record
        rows.append(row)
    return {"fixture_commit": FREEZE, "execution": "none", "rows": rows}


def grade(report):
    oracle = frozen_json("oracle.json")
    for row in report["rows"]:
        row["reference_ast_match"] = False
        if row["policy_valid"]:
            expected = "def normalize_label(label):\n    return " + oracle[row["case"]]["expression"] + "\n"
            row["reference_ast_match"] = ast.dump(ast.parse(expected)) == ast.dump(ast.parse(row["candidate_source"]))
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    with args.out.open("x", encoding="utf-8") as output:
        json.dump(grade(collect()), output, indent=2)
        output.write("\n")
