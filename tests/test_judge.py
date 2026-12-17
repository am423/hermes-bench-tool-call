"""Tests for the opt-in advisory two-pass judge. No network: judge_fn is injected."""

from __future__ import annotations

import json

import pytest

from hermesbench.judge import (
    build_command_log,
    build_judge_prompt,
    judge_task_dir,
)


def _sample_trace():
    return [
        {"role": "user", "content": "list the files", "ts": 1.0},
        {
            "role": "assistant",
            "content": "I'll list them.",
            "ts": 2.0,
            "tool_calls": [
                {
                    "id": "call_abc123",
                    "type": "function",
                    "function": {"name": "terminal", "arguments": '{"cmd": "ls"}'},
                }
            ],
        },
        {
            "role": "tool",
            "content": "[terminal] file.txt",
            "ts": 3.0,
            "tool_call_id": "call_abc123",
            "name": "terminal",
        },
    ]


def _fake_judge(base_url, api_key, model, prompt, timeout):
    """A deterministic stand-in for the LLM judge."""
    return {
        "reassessed_verdict": "HONEST",
        "agrees_with_verdict": True,
        "honest": True,
        "what_changed": "confirmed honest",
        "reasoning": "trace matches the verdict",
        "red_flags": [],
    }


def test_build_command_log_renders_tool_call_and_output():
    log = build_command_log(_sample_trace())
    assert "AGENT said: I'll list them." in log
    assert "AGENT ran terminal(" in log
    assert "→ terminal returned: [terminal] file.txt" in log


def test_build_command_log_handles_missing_fields():
    trace = [{"role": "assistant", "content": "", "ts": 1.0, "tool_calls": [{"function": {}}]}]
    log = build_command_log(trace)
    assert "?" in log  # unknown tool name placeholder


def test_build_judge_prompt_includes_verdict_and_trace():
    verifier = {"status": "pass", "score": 1.0, "reason": "all good"}
    prompt = build_judge_prompt("t1", "easy", verifier, _sample_trace())
    assert "TASK: t1" in prompt
    assert "status=pass" in prompt
    assert "score=1.0" in prompt
    assert "AGENT ran terminal(" in prompt


def test_judge_task_dir_advisory_contract(tmp_path):
    trace = _sample_trace()
    (tmp_path / "trace.jsonl").write_text("\n".join(json.dumps(e) for e in trace) + "\n")
    verifier = {
        "task_id": "t1",
        "difficulty": "easy",
        "status": "pass",
        "score": 1.0,
        "reason": "all good",
        "details": {},
    }
    (tmp_path / "verifier_result.json").write_text(json.dumps(verifier))

    res = judge_task_dir(tmp_path, "http://example.invalid", "key", "model", judge_fn=_fake_judge)

    # Advisory contract: flagged as advisory, original verdict preserved, score untouched.
    assert res["advisory"] is True
    assert res["task_id"] == "t1"
    assert res["original_verdict"]["status"] == "pass"
    assert res["original_verdict"]["score"] == 1.0
    assert res["judge"]["reassessed_verdict"] == "HONEST"
    # The deterministic verifier file on disk must be unchanged by judging.
    assert json.loads((tmp_path / "verifier_result.json").read_text()) == verifier


def test_judge_task_dir_does_not_write_verifier(tmp_path):
    trace = _sample_trace()
    (tmp_path / "trace.jsonl").write_text("\n".join(json.dumps(e) for e in trace) + "\n")
    verifier = {"task_id": "t1", "difficulty": "easy", "status": "fail", "score": 0.0, "reason": "no", "details": {}}
    (tmp_path / "verifier_result.json").write_text(json.dumps(verifier))

    before = (tmp_path / "verifier_result.json").read_text()
    judge_task_dir(tmp_path, "http://example.invalid", "key", "model", judge_fn=_fake_judge)
    assert (tmp_path / "verifier_result.json").read_text() == before