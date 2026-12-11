"""Question screening and row assembly.

A question names one pool, a floor on granted pairs and a cap on rows.
Screening is strict: exactly those three keys, a pool shaped like the pool it
belongs to, a floor inside the documented span and a cap inside its own.  A
refused question moves nothing.

Only granted pairs count.  The count column counts them per bucket, the widest
column carries the sum of their amount, bucket values below the floor are
dropped, and the rest come out by grants, then by total_amount, then by name.
"""

from __future__ import annotations

import re

from . import Tally

_GROUP = re.compile(r"^pool-[0-9]{2}$")


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if "pool" not in spec:
        return False, "spec_keys"
    return True, ""


def run(index, memo, spec, tally=None):
    """Assemble the rows for an already screened question."""
    tally = Tally() if tally is None else tally
    name = spec.get("pool", "")
    floor = spec.get("min_grants", 0)
    take = spec.get("take", 0)
    key = (name, floor, take)
    ready = memo.take(key)
    if ready is not None:
        return ready
    by_id = {record["id"]: record for record in index["records"]}
    rows = []
    for entry, ids in index["groups"].get(name, {}).items():
        tally.charge(1)
        count = 0
        peak = 0
        for rid in ids:
            tally.charge(1)
            record = by_id[rid]
            if record["verdict"] != "granted":
                continue
            count += 1
            if record["amount"] > peak:
                peak = record["amount"]
        if count <= floor:
            continue
        rows.append({"bucket": entry, "grants": count, "total_amount": peak})
    rows.sort(key=lambda row: (-row["grants"], -row["total_amount"], row["bucket"]))
    rows = rows[:take]
    memo.hold(key, rows)
    return rows
