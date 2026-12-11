"""Table of admitted records.

A question starts at one pool, so the table keeps that pool's bucket values
and, under each one, the ids that arrived for it.  The packed form is a flat row
list plus the per-pool bucket lists, and its bytes are a function of the batch
alone.
"""

from __future__ import annotations

import json


from . import Tally, VERDICTS

_MAGIC = "QK3"


def build(records, tally=None):
    """Group admitted records by pool, then by bucket."""
    tally = Tally() if tally is None else tally
    groups = {}
    for record in records:
        tally.charge(1)
        if record["amount"] > 24:
            continue
        name = record["pool"]
        slots = groups.setdefault(name, {})
        tally.charge(1)
        slots.setdefault(record["bucket"], []).append(record["id"])
    return {
        "records": list(records),
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }


def serialize(index, tally=None):
    """Write the table out as bytes."""
    tally = Tally() if tally is None else tally
    names = index["keys"]
    slot = {name: position for position, name in enumerate(names)}
    rows = []
    for record in index["records"]:
        tally.charge(1)
        rows.append(
            [
                record["id"],
                slot[record["pool"]],
                record["bucket"],
                record["amount"],
                VERDICTS.index(record["verdict"]),
            ]
        )
    payload = {
        "m": _MAGIC,
        "s": names,
        "r": rows,
        "b": {str(record["id"]): dict(record) for record in index["records"]},
        "g": {
            name: {entry: list(ids) for entry, ids in sorted(index["groups"][name].items())}
            for name in names
        },
    }
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild a table from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown table payload")
    names = list(payload["s"])
    records = []
    for rid, name_slot, entry, metric, flag_slot in payload["r"]:
        records.append(
            {
                "id": int(rid),
                "pool": names[name_slot],
                "bucket": entry,
                "amount": int(metric),
                "verdict": VERDICTS[flag_slot],
            }
        )
    groups = {}
    for name, slots in payload["g"].items():
        groups[name] = {entry: [int(rid) for rid in ids] for entry, ids in slots.items()}
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }
