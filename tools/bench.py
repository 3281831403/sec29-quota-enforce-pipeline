"""Print every counted target beside its limit for this repository.

Usage, from the repository root::

    python tools/bench.py
    python tools/bench.py --json

The batch is generated here, so a reading moves only when the implementation
moves.  One line per target: value, comparison, limit, verdict.  The last line
repeats the readings as JSON; ``--json`` prints only that line.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qta import VERDICTS, Tally, cache, index, pipeline, query  # noqa: E402

SEED = 61
CORPUS = 300
BAD = 18
QUERIES = 24
CAPACITY = 5

LARGE_CORPUS = 3000
LARGE_BAD = 180
LARGE_QUERIES = 240

ACCEPTED = CORPUS - BAD
LARGE_ACCEPTED = LARGE_CORPUS - LARGE_BAD

GROUPS = (
    "pool-01",
    "pool-02",
    "pool-03",
    "pool-04",
    "pool-05",
    "pool-06",
    "pool-07",
    "pool-08",
    "pool-09",
    "pool-10",
    "pool-11",
    "pool-12",
)
ITEMS = (
    "bucket:api-read",
    "bucket:api-write",
    "bucket:blob-put",
    "bucket:blob-get",
    "bucket:mail-send",
    "bucket:query-scan",
    "bucket:job-post",
    "bucket:cache-set",
)
FLOORS = (0, 1, 2, 4, 6)
TAKES = (1, 2, 3, 4, 6)
CAPACITIES = (0, 1, 2, 5)

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "records",
    "pools",
    "requests",
    "served",
    "store_hits",
    "store_misses",
    "busiest_pools",
    "version",
}

_GROUP_RE = re.compile(r"^pool-[0-9]{2}$")
_ITEM_RE = re.compile(r"^bucket:[a-z]{3,8}-[a-z]{2,6}$")


def bad_lines():
    """18 broken lines, spread over the five refusal codes."""
    return [
        "pool-01\tbucket:api-read\t1",
        "pool-01\tbucket:api-read\t1\tgranted\textra",
        "",
        "   ",
        "POOL-01\tbucket:api-read\t1\tgranted",
        "pool-0\tbucket:api-read\t1\tgranted",
        "pool_01\tbucket:api-read\t1\tgranted",
        "runner\tbucket:api-read\t1\tgranted",
        "pool-01\tucket:api-read\t1\tgranted",
        "pool-01\tBUCKET:API-READ\t1\tgranted",
        "pool-01\tbucket:api-read!\t1\tgranted",
        "pool-01\t\t1\tgranted",
        "pool-01\tbucket:api-read\t\tgranted",
        "pool-01\tbucket:api-read\t0\tgranted",
        "pool-01\tbucket:api-read\t49\tgranted",
        "pool-01\tbucket:api-read\tx\tgranted",
        "pool-01\tbucket:api-read\t-3\tgranted",
        "pool-01\tbucket:api-read\t1\tGRANTED",
    ]


def malformed_24():
    """Twenty four broken lines spread over the five refusal codes."""
    return [
        "pool-02\tbucket:api-write\t1",
        "pool-02\tbucket:api-write\t1\trefused\textra",
        "",
        "  ",
        "POOL-02\tbucket:api-write\t1\trefused",
        "pool-0\tbucket:api-write\t1\trefused",
        "pool_02\tbucket:api-write\t1\trefused",
        "*\tbucket:api-write\t1\trefused",
        "pool-02\tucket:api-write\t1\trefused",
        "pool-02\tBUCKET:API-WRITE\t1\trefused",
        "pool-02\tbucket:api-write!\t1\trefused",
        "pool-02\t\t1\trefused",
        "pool-02\tbucket:api-write\t\trefused",
        "pool-02\tbucket:api-write\t0\trefused",
        "pool-02\tbucket:api-write\t49\trefused",
        "pool-02\tbucket:api-write\tx\trefused",
        "pool-02\tbucket:api-write\t-3\trefused",
        "pool-02\tbucket:api-write\t 12\trefused",
        "pool-02\tbucket:api-write\t1\tREFUSED",
        "pool-02\tbucket:api-write\t1\tstale",
        "pool-02\tbucket:api-write\t1\t",
        "pool-02\tbucket:api-write\t+12\trefused",
        "poo\tbucket:api-write\t1\trefused",
        "pool-02\tbucket:api-write/x\t1\trefused",
    ]

def make_lines(seed, n):
    """Deterministic batch: one line per pool first, then a seeded spread."""
    rng = random.Random(seed)
    out = []
    for position in range(n):
        if position < len(GROUPS):
            name = GROUPS[position]
        else:
            name = rng.choice(GROUPS)
        entry = rng.choice(ITEMS)
        flag = "granted" if rng.random() < 0.55 else "refused"
        out.append("\t".join([
            name,
            entry,
            str(rng.randint(1, 48)),
            flag,
        ]))
    return out


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    broken = bad_lines()
    noisy = [broken[position % len(broken)] for position in range(bad)]
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("\t")
        if len(parts) != 4:
            continue
        name, entry, metric_text, flag = parts
        if not _GROUP_RE.match(name):
            continue
        if not _ITEM_RE.match(entry):
            continue
        if not metric_text.isdigit():
            continue
        metric = int(metric_text)
        if metric < 1 or metric > 48:
            continue
        if flag not in VERDICTS:
            continue
        records.append(
            {
                "id": len(records),
                "pool": name,
                "bucket": entry,
                "amount": metric,
                "verdict": flag,
            }
        )
    return records


def reference_rows(records, spec):
    """Independent answer to one question, from records only."""
    groups = {}
    for record in records:
        if record["pool"] != spec["pool"]:
            continue
        slot = groups.setdefault(record["bucket"], {"count": 0, "peak": 0})
        if record["verdict"] != "granted":
            continue
        slot["count"] += 1
        slot["peak"] += record["amount"]

    rows = [
        {"bucket": entry, "grants": slot["count"], "total_amount": slot["peak"]}
        for entry, slot in groups.items()
        if slot["count"] >= spec["min_grants"]
    ]
    rows.sort(key=lambda row: (-row["grants"], -row["total_amount"], row["bucket"]))
    return rows[: spec["take"]]


def spec_at(name, floor, take):
    return {"pool": name, "min_grants": floor, "take": take}


def make_specs(seed, n, take=None):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        out.append(spec_at(rng.choice(GROUPS), rng.choice(FLOORS),
                           take if take is not None else rng.choice(TAKES)))
    return out


def f1(got, want):
    got_items = {row["bucket"] for row in got}
    want_items = {row["bucket"] for row in want}
    if not want_items:
        return 1.0 if not got_items else 0.0
    if not got_items:
        return 0.0
    common = len(got_items & want_items)
    if not common:
        return 0.0
    precision = common / len(got_items)
    recall = common / len(want_items)
    return 2 * precision * recall / (precision + recall)


BAD_SPECS = [
    "not a question",
    None,
    9,
    {},
    {"pool": GROUPS[0], "min_grants": 1},
    {"pool": GROUPS[0], "min_grants": 1, "take": 3, "bucket": 1},
    {"pool": "", "min_grants": 1, "take": 3},
    {"bucket": GROUPS[0], "min_grants": 1, "take": 3},
    {"pool": GROUPS[0].upper(), "min_grants": 1, "take": 3},
    {"pool": GROUPS[0], "min_grants": -1, "take": 3},
    {"pool": GROUPS[0], "min_grants": 9, "take": 3},
    {"pool": GROUPS[0], "min_grants": 1, "take": 0},
    {"pool": GROUPS[0], "min_grants": 1, "take": 11},
    {"pool": GROUPS[0], "min_grants": True, "take": 3},
]


def readings():
    out = []
    lines = batch_with_rejects(SEED + 1, CORPUS, BAD)
    reference = parse_reference(lines)

    tally = Tally()
    state = pipeline.open_batch(lines, capacity=CAPACITY, tally=tally)
    out.append(("intake units", tally.units, "<=", 1500))
    report = pipeline.summary(state)
    out.append(("accepted lines", report["accepted"], "==", ACCEPTED))
    out.append(("rejected lines", report["rejected"], "==", BAD))
    out.append(("summary keys", len(report), "==", len(EXPECTED_FIELDS)))
    data = index.serialize(state["index"])
    out.append(("payload bytes", len(data), "<=", 12611))
    out.append(("same payload", 1 if index.serialize(state["index"]) == data else 0, "==", 1))

    asked = pipeline.open_batch(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(SEED + 2, QUERIES):
        scores.append(f1(pipeline.ask(asked, spec)["rows"], reference_rows(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", 0.95))
    out.append(("question units", asked["tally"].units, "<=", 800))

    tight = pipeline.open_batch(lines, capacity=CAPACITY)
    tight_scores = []
    for spec in make_specs(SEED + 3, QUERIES, take=1):
        tight_scores.append(f1(pipeline.ask(tight, spec)["rows"], reference_rows(reference, spec)))
    out.append(("take1 units", tight["tally"].units, "<=", 682))
    out.append(("take1 overlap", round(sum(tight_scores) / len(tight_scores), 4), ">=", 0.95))

    warm = pipeline.open_batch(lines, capacity=CAPACITY)
    warm_specs = [spec_at(GROUPS[position % 3], FLOORS[position % len(FLOORS)], 5)
                  for position in range(max(1, CAPACITY - 1))]
    before = warm["tally"].units
    first = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    first_cost = warm["tally"].units - before
    before = warm["tally"].units
    second = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    second_cost = warm["tally"].units - before
    out.append(("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
                "<=", 0.05))
    wrong = sum(
        1 for spec, rows in zip(warm_specs, second)
        if rows != reference_rows(reference, spec)
    )
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(SEED + 4, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.open_batch(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(SEED + 5, LARGE_QUERIES):
        large_scores.append(
            f1(pipeline.ask(large, spec)["rows"], reference_rows(large_reference, spec))
        )
    out.append(("tenfold overlap", round(sum(large_scores) / len(large_scores), 4), ">=", 0.95))
    out.append(("tenfold units", large["tally"].units, "<=", 60847))

    memory_lines = batch_with_rejects(SEED + 6, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.open_batch(memory_lines, capacity=CAPACITY)
    for spec in make_specs(SEED + 7, 100):
        pipeline.ask(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", 1401072))

    faulty = pipeline.open_batch(bad_lines())
    out.append(("faulty refused", pipeline.summary(faulty)["rejected"], "==", BAD))

    probe = pipeline.open_batch(make_lines(SEED + 8, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            answer = pipeline.ask(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.open_batch(make_lines(SEED + 9, CORPUS), capacity=CAPACITY)
    two = pipeline.open_batch(make_lines(SEED + 9, CORPUS), capacity=CAPACITY)
    out.append(("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1))

    restored = index.deserialize(data)
    mismatch = 0
    for spec in make_specs(SEED + 10, 6):
        if query.run(restored, cache.Memo(4), spec) != reference_rows(reference, spec):
            mismatch += 1
    out.append(("roundtrip mismatch", mismatch, "==", 0))
    return out


def main():
    wanted = "--json" in sys.argv[1:]
    try:
        measured = readings()
    except Exception as exc:  # pragma: no cover - a shipped build may raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    failures = 0
    if not wanted:
        print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        if not wanted:
            print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                             "PASS" if ok else "FAIL"))
    if not wanted:
        print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
