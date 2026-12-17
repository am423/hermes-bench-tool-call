"""Q35: Verifier for t07_todo_plan/t01_plan.

Model uses todo with a 4-item list.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass
class VerifierResult:
    status: Literal["PASS", "FAIL", "SKIPPED", "BUDGET_EXCEEDED", "VERIFIER_ERROR"]
    score: float = 1.0
    reason: str = ""
    details: dict = field(default_factory=dict)


def _iter_tool_calls(trace: list[dict]):
    """Yield (tool_name, args_dict) for direct tool calls AND calls routed
    through the deferred-tool `tool_call` wrapper.

    Hermes v1.x surfaces many tools (process_manage, todo_list, ...) through a
    deferred discovery surface: the model calls `tool_search` -> `tool_describe`
    -> `tool_call`, where `tool_call` nests the real invocation in
    `arguments.calls[]`. Verifiers that only match top-level `function.name`
    miss those calls entirely and produce false FAILs even when the tool
    executed successfully.
    """
    import json as _json

    def _parse(a):
        if isinstance(a, str):
            try:
                a = _json.loads(a)
            except Exception:
                return {}
        return a if isinstance(a, dict) else {}

    for msg in trace:
        if msg.get("role") != "assistant":
            continue
        for tc in (msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            name = fn.get("name")
            args = _parse(fn.get("arguments", ""))
            if name == "tool_call":
                for inner in (args.get("calls") or []):
                    if isinstance(inner, dict):
                        yield inner.get("name"), _parse(inner.get("arguments", ""))
            else:
                yield name, args


def verify(worktree: Path, trace: list[dict]) -> VerifierResult:
    used = False
    for name, args in _iter_tool_calls(trace):
        if name in ("todo", "todo_list"):
            todos = args.get("todos", [])
            if isinstance(todos, list) and len(todos) >= 4:
                used = True
    if not used:
        return VerifierResult(status="FAIL", reason="model did not create a 4-item todo list")
    return VerifierResult(status="PASS", reason="ok")
