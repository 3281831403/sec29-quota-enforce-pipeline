"""Public checks for sec29-quota-enforce-pipeline.

The batch is generated deterministically, so a failure is reproducible.  These
checks pin what a batch reports about itself, what a row looks like, how the
floor trims a row list, and that a broken line never reaches the table.
"""

from __future__ import annotations

import json
import random
import re

from qta import VERDICTS, pipeline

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


def test_batch_counts_taken_and_refused_lines():
    lines = make_lines(SEED + 21, 48) + bad_lines()
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 48
    assert report["rejected"] == BAD
    assert report["records"] == 48
    assert sum(report["reject_reasons"].values()) == BAD


def test_row_shape_and_ranking():
    lines = make_lines(SEED + 22, 240)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    spec = spec_at(GROUPS[0], 1, 5)
    answer = pipeline.ask(state, spec)
    assert answer["ok"] is True
    rows = answer["rows"]
    assert isinstance(rows, list)
    assert rows
    assert len(rows) <= 5
    for row in rows:
        assert set(row) == {"bucket", "grants", "total_amount"}
        assert isinstance(row["grants"], int) and not isinstance(row["grants"], bool)
        assert isinstance(row["total_amount"], int)
        assert row["grants"] >= 1
    assert [(row["bucket"], row["grants"], row["total_amount"]) for row in rows] == [
        (row["bucket"], row["grants"], row["total_amount"]) for row in reference_rows(reference, spec)
    ]
    order = [(-row["grants"], -row["total_amount"], row["bucket"]) for row in rows]
    assert order == sorted(order)


def test_floor_narrows_the_row_list():
    lines = make_lines(SEED + 23, 200)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    for floor in FLOORS:
        spec = spec_at(GROUPS[1], floor, 10)
        got = pipeline.ask(state, spec)["rows"]
        assert got == reference_rows(reference, spec), floor
        assert all(row["grants"] >= floor for row in got), floor


def test_refused_lines_stay_out_of_the_table():
    good = make_lines(SEED + 24, 32)
    lines = good[:16] + bad_lines() + good[16:]
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 32
    assert report["rejected"] == BAD
    assert report["records"] == 32
    assert len(state["index"]["records"]) == 32


def test_summary_columns():
    lines = make_lines(SEED + 25, 64)
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["accepted"] == 64
    assert isinstance(report["busiest_pools"], list)
    assert len(report["busiest_pools"]) <= 3
    assert json.loads(pipeline.text(state)) == report
