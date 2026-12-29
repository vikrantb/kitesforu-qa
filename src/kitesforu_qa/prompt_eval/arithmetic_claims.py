"""Lists worked sums a text states wrongly (a measurement, never a gate). English only.

Numbers are read as digits ("2,048", "1.5") or as words ("thirty", "twenty-five", "one hundred and five"). Three
claim shapes are checked, and nothing else:
- an equation: "17 x 23 = 391", "six times seven is 42", "30 years + 10 years = 40 years";
- the same written result-first: "2049 = 7 x 11", "391 equals 17 times 23";
- a sum carried through a conclusion: two quantities in the same unit, an adding word ("add", "plus", "together",
  "combined", "in total"), and a third quantity after "means", "so", "that's", "which gives", "equals", or after
  "then" in an "if ..., then ..." sentence: "if it must stand thirty years, and building takes ten, then plan
  twenty years ahead" (the two make forty).
A quantity in a sequence ("3 years in Paris, then 2 in Rome") is never read as a sum: "then" concludes only after
"if". A claim the shapes do not cover is not checked, so 0 errors means none of THESE shapes is wrong.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_UNITS_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
                "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
                "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
_NUMBER_WORD = "|".join(sorted([*_UNITS_WORDS, *_SCALES], key=len, reverse=True))
_SPELLED = re.compile(rf"\b(?:{_NUMBER_WORD})(?:(?:[\s-]+|\s+and\s+)(?:{_NUMBER_WORD}))*\b", re.I)
_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_UNIT = r"(?:\s+[a-z]+)?"
_OP = r"\s*(\+|plus|-|minus|x|×|\*|times|multiplied by|/|÷|divided by)\s*"
_IS = r"\s*(?:=|equals|is equal to|is|makes|comes to|gives(?: you)?|to get|and you get|you get|that's)\s*"
_EQUATION = re.compile(rf"{_NUM}{_UNIT}{_OP}{_NUM}{_UNIT},?{_IS}{_NUM}\b", re.I)
_RESULT_FIRST = re.compile(rf"{_NUM}{_UNIT}\s*(?:=|equals|is equal to)\s*{_NUM}{_UNIT}{_OP}{_NUM}\b", re.I)
_TIME_UNIT = r"(years?|months?|weeks?|days?|hours?|minutes?|seconds?)"
_NUMBER = re.compile(_NUM)
_UNIT_AFTER = re.compile(rf"\s+{_TIME_UNIT}\b", re.I)
_ADDING = re.compile(r"\b(add|added|adding|plus|together|combined|in total|altogether|sum)\b|\+", re.I)
_CONCLUDES = re.compile(r"\b(means|meaning|so|that's|which gives|gives you|equals)\b|=", re.I)


def numbers_as_digits(text: str) -> str:
    """``text`` with every spelled-out number written in digits: "thirty years" -> "30 years"."""
    def value(m: re.Match) -> str:
        total, current = 0, 0
        for word in re.split(r"[\s-]+", m.group(0).lower()):
            if word == "and":
                continue
            if word in _UNITS_WORDS:
                current += _UNITS_WORDS[word]
            elif word == "hundred":
                current = max(current, 1) * 100
            else:
                total += max(current, 1) * _SCALES[word]
                current = 0
        return str(total + current)
    return _SPELLED.sub(value, text)


def _number(raw: str) -> float:
    return float(raw.replace(",", ""))


def _apply(a: float, op: str, b: float) -> float | None:
    op = op.lower()
    if op in ("+", "plus"):
        return a + b
    if op in ("-", "minus"):
        return a - b
    if op in ("x", "×", "*", "times", "multiplied by"):
        return a * b
    return a / b if b else None


def _same(stated: float, worked: float, stated_raw: str) -> bool:
    decimals = len(stated_raw.split(".")[1]) if "." in stated_raw else 0
    return round(worked, decimals) == round(stated, decimals) or abs(worked - stated) < 1e-9


@dataclass(frozen=True)
class WrongSum:
    claim: str
    worked: str

    def describe(self) -> str:
        return f"{self.claim!r} (worked: {self.worked})"


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def wrong_sums(text: str) -> list[WrongSum]:
    """Every checked claim whose arithmetic is wrong, in the order found."""
    digits = numbers_as_digits(text)
    found: list[WrongSum] = []
    for m in _EQUATION.finditer(digits):
        a, op, b, c = m.group(1), m.group(2), m.group(3), m.group(4)
        worked = _apply(_number(a), op, _number(b))
        if worked is not None and not _same(_number(c), worked, c):
            found.append(WrongSum(m.group(0), f"{a} {op} {b} = {worked:g}"))
    for m in _RESULT_FIRST.finditer(digits):
        c, a, op, b = m.group(1), m.group(2), m.group(3), m.group(4)
        worked = _apply(_number(a), op, _number(b))
        if worked is not None and not _same(_number(c), worked, c):
            found.append(WrongSum(m.group(0), f"{a} {op} {b} = {worked:g}"))
    sents = _sentences(digits)
    for i, s in enumerate(sents):
        claim = _carried_sum(" ".join(sents[i:i + 3])) if _ADDING.search(s) else None
        # One wrong sum read by two shapes ("30 years + 10 years = 50 years") is one claim, not two.
        if claim and all(w.claim not in claim.claim and claim.claim not in w.claim for w in found):
            found.append(claim)
    return found


def _quantities(text: str, start: int = 0, end: int | None = None) -> list[tuple[float, str, int, int]]:
    """(value, unit, start, end) for each number in a time unit, or each operand of a "+", in ``text[start:end]``."""
    end = len(text) if end is None else end
    out = []
    for m in _NUMBER.finditer(text, start, end):
        unit = _UNIT_AFTER.match(text, m.end())
        beside_plus = (text[m.end():m.end() + 3].lstrip().startswith("+")
                       or text[max(0, m.start() - 3):m.start()].rstrip().endswith("+"))
        if unit or beside_plus:
            out.append((_number(m.group(1)), (unit.group(1).lower().rstrip("s") if unit else ""), m.start(),
                        unit.end() if unit else m.end()))
    return out


def _conclusion_end(window: str) -> int | None:
    """Where the conclusion starts: after the first concluding word, or after "then" in an "if ..., then ..."."""
    cue = _CONCLUDES.search(window)
    then = re.search(r"\bif\b.*?\bthen\b", window, re.I | re.S)
    if then and (cue is None or then.end() <= cue.start()):
        return then.end()
    return cue.end() if cue else None


def _carried_sum(window: str) -> WrongSum | None:
    """Two same-unit quantities, then a conclusion and a third: wrong when the third is not their sum."""
    cue_end = _conclusion_end(window)
    if cue_end is None:
        return None
    before = _quantities(window, 0, cue_end)
    after = _quantities(window, cue_end)
    if len(before) != 2 or not after:
        return None
    (a, unit_a, first, _), (b, unit_b, _, _), (c, unit_c, _, last) = before[0], before[1], after[0]
    units = {u for u in (unit_a, unit_b, unit_c) if u}
    if len(units) > 1 or a + b == c:
        return None
    unit = f" {units.pop()}s" if units else ""
    return WrongSum(window[first:last], f"{a:g} + {b:g} = {a + b:g}{unit}, not {c:g}")
