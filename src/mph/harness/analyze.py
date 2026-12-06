"""Reads a stored procedure's SQL and lists what makes it risky to convert. Rules, not a model: each feature is a
pattern in the source, and each feature turns on a test strategy in testgen.py.

The features are the places conversions go wrong: rounding, thresholds, effective dating, nullable columns, name
normalisation, idempotency keys, several writes in one call, grouping, ordering and status literals."""
from __future__ import annotations

import re
from dataclasses import dataclass

PATTERNS = {
    "rounding": r"\bround\s*\(",
    "range_table": r"\bmin_amount\b.*\bmax_amount\b|\bmax_amount\b.*\bmin_amount\b",
    "threshold": r"[<>]=?\s*\d+\b",
    "date_bounds": r"\bbetween\b|\bposted_on\s*<=?|\bvalue_date\s*<=?|\bp_on\b|\bp_to\b",
    "effective_dating": r"\bvalid_from\s*<=",
    "nullable": r"\bis\s+null\b|\bcoalesce\s*\(",
    "normalisation": r"\bupper\s*\(|\bnorm_name\s*\(|\btrim\s*\(|\bregexp_replace\s*\(",
    "idempotency": r"exists\s*\(\s*select\s+1\s+from\s+payments\s+where\s+msg_id",
    "grouping": r"\bgroup\s+by\b",
    "ordering": r"\border\s+by\b[^;]*,|\bover\s*\(\s*order\s+by",
    "status_literals": r"status\s*(=|<>|in)\s*\(?\s*'",
    "balance_check": r"balance_minor\s*<\s*p_amount\s*\+",
    "cross_currency": r"\bconvert_amount\s*\(",
    "date_window": r"\bp_\w+\s*-\s*(p_\w+|\w+\.\w+)",
}


@dataclass(frozen=True)
class Profile:
    name: str
    lines: int
    writes: int
    features: frozenset[str]
    thresholds: tuple[int, ...]
    literals: tuple[str, ...]

    @property
    def multi_write(self) -> bool:
        return self.writes >= 2


def profile(name: str, sql: str) -> Profile:
    body = re.sub(r"--[^\n]*", "", sql)
    low = body.lower()
    feats = {k for k, rx in PATTERNS.items() if re.search(rx, low, re.S)}
    writes = len(re.findall(r"\b(insert\s+into|update\s+\w+\s+(?:\w+\s+)?set)\b", low))
    if writes >= 2:
        feats.add("multi_write")
    thresholds = tuple(sorted({int(x) for x in re.findall(r"[<>]=?\s*(\d+)\b", low) if int(x) > 1}))
    literals = tuple(sorted(set(re.findall(r"'([A-Z_]{3,})'", body))))
    lines = len([x for x in body.splitlines() if x.strip()])
    return Profile(name, lines, writes, frozenset(feats), thresholds, literals)


def split_functions(sql: str) -> dict[str, str]:
    """Function name -> its full `create function` text, from a .sql file."""
    out = {}
    for m in re.finditer(r"create\s+or\s+replace\s+function\s+(\w+)\s*\(.*?\$\$(.*?)\$\$", sql, re.S | re.I):
        out[m.group(1)] = m.group(0)
    return out
