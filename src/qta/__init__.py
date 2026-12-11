"""Quota draw ledger.  Each pool hands out amounts from its buckets and every draw is written down as granted or refused so the nightly settlement can see where a tenant ran past its ceiling.

Stages exchange plain dicts; these shapes are the frozen contract:

    Record = {"id": int, "pool": str, "bucket": str, "amount": int,
              "verdict": str}
    Row    = {"bucket": str, "grants": int, "total_amount": int}
    Spec   = {"pool": str, "min_grants": int, "take": int}

One line is one draw: which pool asked, which bucket it drew from, how much it asked for and whether the draw was granted or refused.  A row is one bucket on one pool: how many draws were granted and the total amount behind them.

Every stage charges abstract work units for what it touches.  A caller may hand
in a :class:`Tally`; without one the stage keeps a throw-away counter.
"""

from __future__ import annotations

__all__ = ["Tally", "VERDICTS", "__version__"]

__version__ = "1"

VERDICTS = ("refused", "granted")


class Tally:
    """Counts abstract work units charged by the stages that touch a line."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def charge(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Tally(units=%d)" % self.units
