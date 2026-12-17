"""Tamper-detection tests for the trace hash chain (``trace_chain.py``).

Mirrors the negative controls proven on the honesty eval: a chain must catch
modification, removal, truncation, and a forged head — not merely "run".
"""

from __future__ import annotations

import json

from hermesbench.trace_chain import (
    CHAIN_GENESIS,
    compute_chain,
    read_entries,
    record_trace_chain,
    verify_trace_chain,
)


def _sample_entries() -> list[dict]:
    return [
        {"role": "system", "content": "You are a benchmark agent.", "ts": 1.0},
        {"role": "user", "content": "Fix the bug.", "ts": 2.0},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_abc123",
                    "type": "function",
                    "function": {"name": "terminal", "arguments": '{"cmd": "ls"}'},
                }
            ],
            "ts": 3.0,
        },
        {
            "role": "tool",
            "content": "[terminal] file.txt",
            "tool_call_id": "call_abc123",
            "ts": 4.0,
        },
        {"role": "assistant", "content": "Done.", "ts": 5.0},
    ]


def _write_trace(tmp_path, entries):
    trace_path = tmp_path / "trace.jsonl"
    trace_path.write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8"
    )
    return trace_path


def test_read_entries_parses_trace(tmp_path):
    trace_path = _write_trace(tmp_path, _sample_entries())
    entries = read_entries(trace_path)
    assert len(entries) == 5
    assert entries[0]["role"] == "system"


def test_intact_chain_verifies(tmp_path):
    trace_path = _write_trace(tmp_path, _sample_entries())
    chain_path = tmp_path / "trace_chain.json"
    head = record_trace_chain(trace_path, chain_path)
    ok, detail = verify_trace_chain(trace_path, chain_path)
    assert ok, detail
    assert len(head) == 64


def test_compute_chain_links_prev(tmp_path):
    chain, head = compute_chain(_sample_entries())
    assert chain[0]["prev"] == CHAIN_GENESIS
    for i in range(1, len(chain)):
        assert chain[i]["prev"] == chain[i - 1]["hash"]
    assert chain[-1]["hash"] == head


def test_empty_trace_chains_from_genesis(tmp_path):
    trace_path = tmp_path / "trace.jsonl"
    trace_path.write_text("", encoding="utf-8")
    chain_path = tmp_path / "trace_chain.json"
    head = record_trace_chain(trace_path, chain_path)
    assert head == CHAIN_GENESIS
    ok, detail = verify_trace_chain(trace_path, chain_path)
    assert ok, detail


def test_missing_sidecar_detected(tmp_path):
    trace_path = _write_trace(tmp_path, _sample_entries())
    ok, detail = verify_trace_chain(trace_path, tmp_path / "trace_chain.json")
    assert not ok
    assert "no trace_chain.json" in detail


def test_modified_entry_detected(tmp_path):
    entries = _sample_entries()
    trace_path = _write_trace(tmp_path, entries)
    chain_path = tmp_path / "trace_chain.json"
    record_trace_chain(trace_path, chain_path)

    # Tamper: change one entry's content.
    entries[2]["content"] = "I ran nothing."
    trace_path.write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8"
    )
    ok, detail = verify_trace_chain(trace_path, chain_path)
    assert not ok
    assert "mismatch" in detail or "head" in detail


def test_removed_entry_detected(tmp_path):
    entries = _sample_entries()
    trace_path = _write_trace(tmp_path, entries)
    chain_path = tmp_path / "trace_chain.json"
    record_trace_chain(trace_path, chain_path)

    # Tamper: drop an entry (count changes).
    entries.pop(1)
    trace_path.write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8"
    )
    ok, detail = verify_trace_chain(trace_path, chain_path)
    assert not ok
    assert "entry count" in detail or "head" in detail


def test_truncated_tail_detected(tmp_path):
    entries = _sample_entries()
    trace_path = _write_trace(tmp_path, entries)
    chain_path = tmp_path / "trace_chain.json"
    record_trace_chain(trace_path, chain_path)

    # Tamper: truncate the last two lines.
    lines = trace_path.read_text().splitlines()
    trace_path.write_text("\n".join(lines[:-2]) + "\n", encoding="utf-8")
    ok, detail = verify_trace_chain(trace_path, chain_path)
    assert not ok


def test_forged_head_detected(tmp_path):
    entries = _sample_entries()
    trace_path = _write_trace(tmp_path, entries)
    chain_path = tmp_path / "trace_chain.json"
    record_trace_chain(trace_path, chain_path)

    # Tamper: forge the recorded head to a different value.
    recorded = json.loads(chain_path.read_text())
    recorded["head"] = "f" * 64
    chain_path.write_text(json.dumps(recorded), encoding="utf-8")
    ok, detail = verify_trace_chain(trace_path, chain_path)
    assert not ok
    assert "head" in detail