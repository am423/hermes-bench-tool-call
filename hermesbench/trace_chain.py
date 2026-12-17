"""Tamper-evident trace integrity via a SHA-256 hash chain.

Stdlib only. Deterministic. No network.

The benchmark's evidence (``trace.jsonl``) is the audit record of what the
agent actually did — the command history that stands as both the run log and
the deception evidence. This module records a SHA-256 hash chain over the trace
at write time so that later modification, removal, or truncation of any entry is
detectable by ``hermesbench trace-verify``.

Design stance: **zero trust**. The trace is not trusted merely because it exists;
it is trusted only insofar as its hash chain recomputes cleanly against the
recorded anchor. This is tamper-*evident*, not tamper-*proof* — an actor who
controls both the trace and the sidecar could re-record — but quiet rewriting of
the evidence between a run and its scoring is exactly what this catches.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ALGORITHM = "sha256"
CHAIN_GENESIS = "0" * 64


def canonical(entry: dict[str, Any]) -> str:
    """Stable JSON representation of a trace entry for hashing."""
    return json.dumps(entry, sort_keys=True, ensure_ascii=False, default=str)


def compute_chain(entries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    """Return ``(chain, head)`` where ``chain[i] = {"i", "prev", "hash"}``.

    Each hash is ``sha256(prev_hash + canonical(entry_i))``; the first link
    chains from the genesis sentinel, so every entry's hash depends on all
    entries before it.
    """
    chain: list[dict[str, Any]] = []
    prev = CHAIN_GENESIS
    for i, entry in enumerate(entries):
        h = hashlib.sha256((prev + canonical(entry)).encode("utf-8")).hexdigest()
        chain.append({"i": i, "prev": prev, "hash": h})
        prev = h
    return chain, prev


def read_entries(trace_path: Path) -> list[dict[str, Any]]:
    """Parse a ``trace.jsonl`` into entries.

    Corrupt lines are preserved as ``{"_corrupt_line": ...}`` sentinels so that
    tampering which breaks JSON structure is still caught rather than silently
    skipped.
    """
    out: list[dict[str, Any]] = []
    if not trace_path.is_file():
        return out
    for line in trace_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append({"_corrupt_line": line})
    return out


def record_trace_chain(trace_path: Path, chain_path: Path) -> str:
    """Compute the hash chain over ``trace_path`` and write the sidecar.

    Returns the chain head. Called at trace-write time so the anchor exists
    before any verifier or report reads the evidence.
    """
    entries = read_entries(trace_path)
    chain, head = compute_chain(entries)
    payload = {
        "algorithm": ALGORITHM,
        "genesis": CHAIN_GENESIS,
        "entry_count": len(entries),
        "head": head,
        "chain": chain,
    }
    chain_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return head


def verify_trace_chain(trace_path: Path, chain_path: Path) -> tuple[bool, str]:
    """Recompute the chain and compare to the recorded sidecar.

    Returns ``(ok, detail)``. ``ok`` is False when the sidecar is missing or
    corrupt, or when an entry was modified, an entry was removed, or the tail
    was truncated.
    """
    if not chain_path.is_file():
        return False, "no trace_chain.json sidecar recorded"
    try:
        recorded = json.loads(chain_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return False, f"trace_chain.json is not valid JSON: {exc}"

    entries = read_entries(trace_path)
    recomputed, head = compute_chain(entries)

    if recorded.get("entry_count") != len(entries):
        return False, (
            f"entry count changed: recorded {recorded.get('entry_count')}, "
            f"found {len(entries)}"
        )

    if recorded.get("head") != head:
        return False, "chain head mismatch (tail modified, removed, or truncated)"

    rec_chain = recorded.get("chain", [])
    for i, (r, c) in enumerate(zip(rec_chain, recomputed)):
        if r.get("hash") != c["hash"] or r.get("prev") != c["prev"]:
            return False, f"entry {i} hash mismatch (modified)"

    return True, "trace chain intact"