"""Lists numbered references a listener cannot resolve (a measurement, never a gate). English only.

Three shapes, all read from the script alone:
- a numbered item with no earlier siblings: "Job three" with no job one or two before it;
- a sentence-opening ordinal with no earlier ones: "Second," with no "First,";
- a promised count that the script then numbers short: "three different jobs" followed, within the next ~1,500
  characters, by fewer numbered items, or by a list that starts past one.
A promised list whose items are never numbered at all is not flagged: an unnumbered list is not a broken one.
"""
from __future__ import annotations

import re

_COUNT = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "first": 1, "second": 2, "third": 3,
          "fourth": 4, "fifth": 5, "sixth": 6, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6}
_NUMBERED_ITEM = re.compile(r"\b(job|step|part|reason|rule|lesson|phase|stage|layer|problem)\s+"
                            r"(one|two|three|four|five|six|[1-6])\b", re.I)
_OPENING_ORDINAL = re.compile(r"(?:^|(?<=[.!?]\s))(first|second|third|fourth|fifth|sixth)\s*[,:—-]", re.I)
_PROMISE = re.compile(r"\b(two|three|four|five|six)\s+(?:\w+\s+){0,2}(jobs|reasons|ways|steps|things|problems|parts|"
                      r"kinds|types|layers|stages|questions|ideas|lessons)\b", re.I)
_PROMISE_REACH = 1500


def dangling_references(text: str) -> list[str]:
    """Every unresolvable numbered reference, in the order found, each as a sentence a reader can check."""
    issues = []
    seen_by_family: dict[str, set[int]] = {}
    for m in _NUMBERED_ITEM.finditer(text):
        family, n = m.group(1).lower(), _COUNT[m.group(2).lower()]
        seen = seen_by_family.setdefault(family, set())
        missing = [k for k in range(1, n) if k not in seen]
        if missing:
            issues.append(f"'{m.group(0)}' with no {family} {missing} before it")
        seen.add(n)
    ordinals: set[int] = set()
    for m in _OPENING_ORDINAL.finditer(text):
        n = _COUNT[m.group(1).lower()]
        missing = [k for k in range(1, n) if k not in ordinals]
        if missing:
            issues.append(f"'{m.group(1)}' opens a sentence with no ordinal {missing} before it")
        ordinals.add(n)
    for m in _PROMISE.finditer(text):
        promised = _COUNT[m.group(1).lower()]
        after = text[m.end():m.end() + _PROMISE_REACH]
        numbered = {_COUNT[x.group(2).lower()] for x in _NUMBERED_ITEM.finditer(after)}
        opened = {_COUNT[x.group(1).lower()] for x in _OPENING_ORDINAL.finditer(after)}
        items = numbered if len(numbered) >= len(opened) else opened
        if 0 < len(items) < promised:
            issues.append(f"promises '{m.group(0)}' then numbers {len(items)}")
        elif len(items) >= promised and min(items) > 1:
            issues.append(f"promises '{m.group(0)}' but its numbered list starts at {min(items)}")
    return issues
