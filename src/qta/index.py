"""Table of admitted records.

A question starts at one pool, so the table keeps that pool's bucket values
and, under each one, the ids that arrived for it.  The packed form is a flat
row list plus the pool and bucket vocabularies; its bytes are a function of the
batch alone and a pack/unpack/pack cycle is byte identical.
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
        name = record["pool"]
        slots = groups.setdefault(name, {})
        tally.charge(1)
        slots.setdefault(record["bucket"], []).append(record["id"])
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }


def serialize(index, tally=None):
    """Write the table out as a compact, canonical byte payload."""
    tally = Tally() if tally is None else tally
    names = list(index["keys"])
    pool_slot = {name: position for position, name in enumerate(names)}
    buckets = sorted({record["bucket"] for record in index["records"]})
    bucket_slot = {entry: position for position, entry in enumerate(buckets)}
    verdict_slot = {verdict: position for position, verdict in enumerate(VERDICTS)}
    rows = []
    for record in index["records"]:
        tally.charge(1)
        rows.append(
            [
                pool_slot[record["pool"]],
                bucket_slot[record["bucket"]],
                record["amount"],
                verdict_slot[record["verdict"]],
            ]
        )
    payload = {
        "m": _MAGIC,
        "p": names,
        "b": buckets,
        "r": rows,
    }
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild a table from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown table payload")
    names = list(payload["p"])
    buckets = list(payload["b"])
    records = []
    groups = {}
    for rid, row in enumerate(payload["r"]):
        name_slot, entry_slot, metric, flag_slot = row
        record = {
            "id": rid,
            "pool": names[name_slot],
            "bucket": buckets[entry_slot],
            "amount": int(metric),
            "verdict": VERDICTS[flag_slot],
        }
        records.append(record)
        groups.setdefault(record["pool"], {}).setdefault(record["bucket"], []).append(rid)
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }
