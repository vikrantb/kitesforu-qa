"""Lists the terms a listener hears before, or without, their meaning (a measurement, never a gate). English only.

A candidate term is an acronym or code (NIST, FIPS 203, ML-KEM, RSA-2048), a named method ("Mosca's inequality",
"Grover's algorithm"), or a rare word: six or more letters and not in ``everyday_words.txt`` once a plural, -ed,
-ing or -ly ending is taken off, widened to the rare or adjective-shaped word before it ("quadratic speedup").

A term counts as explained when a plain meaning sits in the sentence of its first use or the one after it: the
description first and the name in a short "That's ballast." sentence, "called X", "known as X", "X means",
"X, which is", "X — a ...". A meaning built from other unexplained terms ("PQC, called ML-KEM") does not count.

Known without a meaning: a short list every general adult listener knows (US, NASA, AI), an all-caps word said for
emphasis (NOT, NEVER: one of the list's most frequent words, or an everyday word of five or more letters), and every
word of the row's audience line. Unexplained terms that share a head word
are one term: RSA and RSA-2048, VPN and VPNs, FIPS 203 and FIPS 204, "quadratic" and "quadratic speedup".

It reads English only; a caller measuring another language reports "not measured". Its limits, seen on the two
scripts it was written against (so neither is a held-out test):
- a frequency list cannot see an everyday word used in a technical sense ("key", "migration");
- a plain word the list happens to lack ("tampered") is flagged;
- an acronym GPT-2 met lowercase often enough to rank among its most frequent words ("HTTP") reads as emphasis.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

EVERYDAY_WORDS_FILE = Path(__file__).with_name("everyday_words.txt")

#: What a general adult listener already knows, US-centred. Versioned with the audience, never tuned on a script.
GENERALLY_KNOWN = frozenset({
    "US", "U.S.", "USA", "UK", "EU", "UN", "NASA", "FBI", "CIA", "NSA", "AI", "TV", "GPS", "DNA", "CEO", "COVID",
    "Wi-Fi", "PC", "ID", "OK", "NFL", "NBA", "BBC", "CNN", "IRS", "ATM", "PIN", "SUV", "DIY", "FAQ", "AM", "PM",
    "YouTube", "Google", "Apple", "Microsoft", "Amazon", "Facebook", "iPhone", "Android", "Bitcoin", "I",
})
_MEANING_AFTER = re.compile(r"^(that'?s|that is|those are|this is|these are|it'?s called|we call (it|this|that)|"
                            r"engineers call (it|this|that)|that'?s called)\b", re.I)
_NAMED_METHOD = re.compile(r"\b([A-Z][a-z]+(?:'s)? (?:algorithm|inequality|law|theorem|principle|rule|paradox|"
                           r"constant|equation|effect|problem))\b")
_ACRONYM = re.compile(r"\b([A-Z]{2,}[A-Za-z]*(?:-[A-Z0-9]+)*(?: \d{2,4}(?:\.\d)?)?|[A-Z][a-z]+-[A-Z][a-z]+)\b")
_POINTING_WORDS = frozenset({"the", "this", "that", "these", "those", "a", "an", "our", "their", "his", "her", "its"})
_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")
_ENDINGS = ("ally", "ieth", "iest", "ier", "ies", "ings", "ing", "ments", "ment", "ness", "able", "ists", "ist",
            "ly", "es", "ed", "s")
_PREFIXES = ("counter", "under", "over", "out", "dis", "mis", "pre", "re", "un", "im", "in", "de")


#: The line in everyday_words.txt above which its words are the most frequent (token id under 10,000).
FREQUENT_BAND_END = "# --- token id 10,000 and above"


@lru_cache(maxsize=1)
def _word_bands() -> tuple[frozenset[str], frozenset[str]]:
    """(the most frequent words, every everyday word), read once from the vendored list."""
    lines = EVERYDAY_WORDS_FILE.read_text(encoding="utf-8").splitlines()
    end = next(i for i, line in enumerate(lines) if line.startswith(FREQUENT_BAND_END))
    words = lambda part: frozenset(w.strip() for w in part if w.strip() and not w.startswith("#"))  # noqa: E731
    return words(lines[:end]), words(lines)


def everyday_words() -> frozenset[str]:
    return _word_bands()[1]


def most_frequent_words() -> frozenset[str]:
    return _word_bands()[0]


def is_emphasis(term: str) -> bool:
    """An all-caps word said for emphasis, not an acronym: NOT and NEVER are, TCP and SQL are not."""
    word = term.lower()
    return term.isalpha() and term.isupper() and (
        word in most_frequent_words() or (len(word) >= 5 and word in everyday_words()))


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def _is_everyday(word: str, depth: int = 2) -> bool:
    """In the list, or an everyday word with a common ending or prefix added (two such steps at most).

    Compounds are deliberately NOT split: "superposition" and "blockchain" are two everyday halves and still jargon."""
    common = everyday_words()
    if word in common:
        return True
    if depth == 0:
        return False
    for ending in _ENDINGS:
        stem = word[: -len(ending)]
        if word.endswith(ending) and len(stem) >= 3 and any(
                _is_everyday(s, depth - 1) for s in (stem, stem + "e", stem + "y")):
            return True
    return any(word.startswith(p) and len(word) - len(p) >= 5 and _is_everyday(word[len(p):], depth - 1)
               for p in _PREFIXES)


def is_rare(word: str) -> bool:
    """Six or more letters, and not an everyday word or an everyday word with a common ending or prefix."""
    w = word.lower().strip("'’")
    if len(w) < 6 or not w.isalpha():
        return False
    return not _is_everyday(w)


@dataclass(frozen=True)
class Listener:
    """What the listener knows before the script starts: the general list plus the words of the audience line."""

    audience_words: frozenset[str] = frozenset()

    @classmethod
    def from_audience_line(cls, line: str) -> Listener:
        return cls(frozenset(w.lower().strip("'’") for w in _WORD.findall(line or "")))

    def knows(self, term: str) -> bool:
        if term in GENERALLY_KNOWN or term.split()[0] in GENERALLY_KNOWN:
            return True
        words = [w.lower().strip("'’") for w in _WORD.findall(term)]
        return bool(words) and all(w in self.audience_words for w in words)


def candidates(sentence: str, listener: Listener) -> list[str]:
    """The candidate terms in one sentence, each once, in the order found."""
    found = []
    for m in _NAMED_METHOD.finditer(sentence):
        if m.group(1).split()[0].lower() not in _POINTING_WORDS:
            found.append(m.group(1))
    for m in _ACRONYM.finditer(sentence):
        term = m.group(1)
        if term in {"I", "A", "OK"} or is_emphasis(term):
            continue
        found.append(term)
    words = _WORD.findall(sentence)
    for i, w in enumerate(words):
        if is_rare(w) and not w[0].isupper():
            before = words[i - 1].lower() if i else ""
            widened = before and (is_rare(before) or before.endswith(("ic", "al", "ive", "ete")))
            found.append(f"{before} {w.lower()}" if widened else w.lower())
    seen: set[str] = set()
    unique = []
    for term in found:
        if term.lower() not in seen and not listener.knows(term):
            seen.add(term.lower())
            unique.append(term)
    return unique


def _explained(term: str, sents: list[str], i: int, unexplained_so_far: list[str], listener: Listener) -> bool:
    """Whether a plain meaning of ``term`` sits in sentence ``i`` (its first use) or the next one."""
    s = sents[i]
    nxt = sents[i + 1] if i + 1 < len(sents) else ""
    t = re.escape(term)
    if _MEANING_AFTER.match(s) and len(s.split()) <= 9 and i > 0:
        return True  # the description came first and this short sentence names it: "That's ballast."
    m = re.search(rf"(called|known as|named|which we call)\s+(the\s+)?{t}", s, re.I)
    if m:
        before = s[:m.start()].lower()
        return not any(u.lower() in before for u in unexplained_so_far if u != term)
    m = re.search(rf"{t}(?:'s)?\s*(,|—|–|:|\(|-)?\s*(which|that|meaning|means|is|are|refers to|stands for|a |an |the )",
                  s, re.I)
    if m:
        tail_terms = candidates(s[m.end():], listener)
        return not any(c in unexplained_so_far or _ACRONYM.fullmatch(c) for c in tail_terms)
    if _MEANING_AFTER.match(nxt) and len(nxt.split()) <= 9:
        return True
    return bool(re.match(r"(it|this|that|they)\s+(means|is|are|describes|lets|allows)\b", nxt, re.I)
                and len(s.split()) <= 14)


def _bare(word: str) -> str:
    """A word without its possessive, a trailing number code or a plural: RSA-2048 -> rsa, VPNs -> vpn."""
    word = re.sub(r"-\d+$", "", re.sub(r"['’]s$", "", word))
    if len(word) > 2 and word.endswith("s") and word[:-1].isupper():
        word = word[:-1]
    word = word.lower()
    return word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word


def merge_keys(term: str) -> frozenset[str]:
    """The words two unexplained terms are merged on when they share one.

    A named method merges on its name ("Grover's algorithm" -> grover, never "algorithm", which Shor's shares);
    an acronym or code on its letters (FIPS 203 -> fips); a rare-word phrase on its rare words only, so the plain
    modifier it was widened with ("central codebase") joins nothing."""
    words = term.split()
    if _NAMED_METHOD.fullmatch(term):
        return frozenset({_bare(words[0])})
    if words[0][:1].isupper():
        return frozenset({_bare(words[0])})
    return frozenset(_bare(w) for w in words if is_rare(w)) or frozenset({_bare(words[-1])})


@dataclass
class TermReport:
    words: int
    candidates: int
    unexplained: list[str] = field(default_factory=list)          # one per head word, first-seen spelling
    merged: dict[str, list[str]] = field(default_factory=dict)    # first-seen spelling -> every spelling it merged
    explained: list[str] = field(default_factory=list)

    @property
    def unmerged_count(self) -> int:
        return sum(len(v) for v in self.merged.values())


def terms_before_meaning(text: str, audience_line: str = "") -> TermReport:
    """Every candidate term at its first use, explained or not; unexplained ones merged by head word."""
    listener = Listener.from_audience_line(audience_line)
    sents = sentences(text)
    first_seen: set[str] = set()
    unexplained_raw: list[str] = []
    explained: list[str] = []
    for i, s in enumerate(sents):
        for term in candidates(s, listener):
            if term.lower() in first_seen:
                continue
            first_seen.add(term.lower())
            if _explained(term, sents, i, unexplained_raw, listener):
                explained.append(term)
            else:
                unexplained_raw.append(term)
    merged: dict[str, list[str]] = {}
    keys_of: dict[str, set[str]] = {}
    for term in unexplained_raw:
        keys = merge_keys(term)
        display = next((d for d, k in keys_of.items() if k & keys), term)
        merged.setdefault(display, []).append(term)
        keys_of.setdefault(display, set()).update(keys)
    return TermReport(words=len(text.split()), candidates=len(first_seen), unexplained=list(merged),
                      merged=merged, explained=explained)
