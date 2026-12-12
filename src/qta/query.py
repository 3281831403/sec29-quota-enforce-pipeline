"""Question screening and row assembly.

A question names one pool, a floor on granted pairs and a cap on rows.
Screening is strict: exactly those three keys, a pool shaped like the pool it
belongs to, a floor inside the documented span (``0..8``) and a cap inside its
own (``1..10``).  Booleans are not integers here.  A refused question moves
nothing.

Only granted pairs count.  The count column counts them per bucket, the widest
column carries the sum of their amount, bucket values below the floor are
dropped (a bucket with exactly ``min_grants`` grants stays), and the rest come
out by grants, then by total_amount, then by name.
"""

from __future__ import annotations

import re

from . import Tally

_GROUP = re.compile(r"^pool-[0-9]{2}$")

FLOOR_MIN = 0
FLOOR_MAX = 8
TAKE_MIN = 1
TAKE_MAX = 10

_SPEC_KEYS = frozenset(("pool", "min_grants", "take"))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if set(spec.keys()) != _SPEC_KEYS:
        return False, "spec_keys"
    name = spec["pool"]
    if not isinstance(name, str) or not _GROUP.match(name):
        return False, "pool_shape"
    floor = spec["min_grants"]
    if not _is_int(floor) or not (FLOOR_MIN <= floor <= FLOOR_MAX):
        return False, "floor_range"
    take = spec["take"]
    if not _is_int(take) or not (TAKE_MIN <= take <= TAKE_MAX):
        return False, "take_range"
    return True, ""


def run(index, memo, spec, tally=None):
    """Assemble the rows for an already screened question."""
    tally = Tally() if tally is None else tally
    name = spec["pool"]
    floor = spec["min_grants"]
    take = spec["take"]
    key = (name, floor, take)
    ready = memo.take(key)
    if ready is not None:
        return ready
    by_id = index["by_id"]
    rows = []
    for entry, ids in index["groups"].get(name, {}).items():
        tally.charge(1)
        count = 0
        total_amount = 0
        for rid in ids:
            tally.charge(1)
            record = by_id[rid]
            if record["verdict"] != "granted":
                continue
            count += 1
            total_amount += record["amount"]
        if count < floor:
            continue
        rows.append({"bucket": entry, "grants": count, "total_amount": total_amount})
    rows.sort(key=lambda row: (-row["grants"], -row["total_amount"], row["bucket"]))
    rows = rows[:take]
    memo.hold(key, rows)
    return rows
