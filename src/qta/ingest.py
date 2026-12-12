"""Intake for one batch.

Each line carries four tab separated facts and is taken whole or refused under
the first rule it broke.  A refused line never reaches the table, and every
refusal is counted under its own code so the nightly summary can explain a short
batch.  Nothing downstream ever sees a half-read line.

The acceptance rules mirror the settlement reference exactly: the pool must be
``pool-`` followed by exactly two digits, the bucket must match the fixed
bucket grammar, the amount must be a decimal integer in ``1..48`` and the
verdict must be one of the two known verdicts.
"""

from __future__ import annotations

import re
import sys

from . import Tally, VERDICTS

_GROUP = re.compile(r"^pool-[0-9]{2}$")
_ITEM = re.compile(r"^bucket:[a-z]{3,8}-[a-z]{2,6}$")

AMOUNT_MIN = 1
AMOUNT_MAX = 48


def _intern(text):
    """Canonicalise equal vocabulary strings so a 3000-line batch keeps one
    shared copy of each pool/bucket/verdict value instead of one substring
    object per line."""
    return sys.intern(text)


def read(lines, tally=None):
    """Split raw lines into records; returns ``(records, refused)``."""
    tally = Tally() if tally is None else tally
    records = []
    refused = {}

    def refuse(code):
        refused[code] = refused.get(code, 0) + 1

    for line in lines:
        tally.charge(1)
        parts = line.strip().split("\t")
        if len(parts) != 4:
            refuse("bad_shape")
            continue
        name, entry, metric_text, flag = parts
        if not _GROUP.match(name):
            refuse("bad_pool")
            continue
        if not _ITEM.match(entry):
            refuse("bad_bucket")
            continue
        if not metric_text.isdigit():
            refuse("bad_amount")
            continue
        try:
            metric = int(metric_text)
        except ValueError:
            refuse("bad_amount")
            continue
        if metric < AMOUNT_MIN or metric > AMOUNT_MAX:
            refuse("bad_amount")
            continue
        if flag not in VERDICTS:
            refuse("bad_verdict")
            continue
        tally.charge(2)
        records.append(
            {
                "id": len(records),
                "pool": _intern(name),
                "bucket": _intern(entry),
                "amount": metric,
                "verdict": _intern(flag),
            }
        )
    return records, refused
