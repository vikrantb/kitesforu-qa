"""Says which of a confirmed brief's must-include asks a script delivers (a measurement, never a gate). English only.

Each ask is sorted into one of four kinds, and only the first three are checked:
- a call to action ("Subscribe and share it with a friend"): delivered by the ticked end-of-video
  call to action (``end_cta``) when it covers every part the ask names (like, subscribe, share, comment), or else by
  the script saying each part;
- something to say ("Say the figures are estimates", "end by thanking the volunteers"): delivered when every
  content word after the verb sits in one window of three consecutive sentences;
- a subject ("the components", "how A, B and C are doing it"): named when at least two-thirds of its content words
  appear anywhere in the script, a word-overlap proxy that a synonym defeats;
- an ask about form, length, structure or research ("a calm 12 minute episode", "use recent sources",
  "begin with the history"): not checkable from the text, and reported as left to the judges.
Words are matched whole, case-insensitively, with a plural or possessive ending taken off.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

CTA_PARTS = ("like", "subscribe", "share", "comment")
_CTA_ASK = re.compile(r"\bsubscrib|\bshare (it|this|the video|with)\b|\b(leave|drop|post) a comment\b|\bcomment below\b|"
                      r"\b(like|follow) (the|this|our) (video|channel|page)\b", re.I)
_PART_IN_ASK = {
    "like": re.compile(r"\blike\s*(,|and\b|the\b|this\b|our\b|button\b)", re.I),
    "subscribe": re.compile(r"\bsubscrib", re.I),
    "share": re.compile(r"\bshar(e|ing)\b", re.I),
    "comment": re.compile(r"\bcomment|\bsay what\b|\btell us\b|\blet us know\b", re.I),
}
_PART_IN_SCRIPT = {
    "like": re.compile(r"\b(hit|tap|smash|give|leave)\b[^.]{0,25}\blike\b|\blike (button|this video|the video)\b|"
                       r"\blike,? (and )?subscribe\b", re.I),
    "subscribe": re.compile(r"\bsubscrib", re.I),
    "share": re.compile(r"\bshare (this|it|the video|the episode|with)\b|\bsend (this|it) to\b", re.I),
    "comment": re.compile(r"\bcomment|\blet us know\b|\btell us\b", re.I),
}
_SAY_ASK = re.compile(r"^(?:(?:finally|also|and|then|please|at the end)[,]?\s+)*"
                      r"(say|tell|remind|thank|mention|state|note|add|end (?:with|by|on)|close (?:with|by|on)|credit|"
                      r"acknowledge|disclose|ask|explain that|make clear|clarify)\b\s*(.*)$", re.I | re.S)
_FORM_ASK = re.compile(r"\b\d+(\.\d+)?\s*(min|mins|minutes?|hours?|seconds?)\b|\bminutes?\b|\bvideo\b|\bepisode\b|"
                       r"\bengaging\b|\binformative\b|\bdetailed\b|\bdeep dive\b|\bdepth\b|\bsurface\b|\btold\b|"
                       r"\bstyle\b|\btone\b|\bfriendly\b|\bmaximum\b|\bsources?\b|\barticle\b|"
                       r"^(create|make|produce|go|find|search|research|look up|do not|don't|keep|use|start|begin|open)\b",
                       re.I)
_STOP = frozenset("""a an the of to for and or but in on at by with from as is are was were be been being it its this that
these those they them their there here who what how why when where which about into than then so not no nor do does
did done doing have has had can could will would should may might must just also all some any our us we you your
yourself yourselves themselves him his her she he me my i one ones way""".split())
_LISTENER_WORDS = frozenset("listener listeners viewer viewers audience people everyone anyone others folks".split())
_GENERIC = frozenset("""interesting famous fun thing things something somethings other big more most important good great
best really very lot lots many much new latest""".split())
_TOKEN = re.compile(r"[A-Za-z][A-Za-z'’]*")


def _bare(word: str) -> str:
    """Lower case without a possessive or a plural: "companies" -> company, "views" -> view; "famous" stays."""
    w = re.sub(r"['’]s$", "", word.lower())
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w


def content_words(text: str, *, drop_generic: bool = False) -> list[str]:
    drop = _STOP | _LISTENER_WORDS | (_GENERIC if drop_generic else frozenset())
    words = (t.lower() for t in _TOKEN.findall(text))
    return list(dict.fromkeys(_bare(w) for w in words if len(w) >= 3 and w not in drop and _bare(w) not in drop))


@dataclass
class Ask:
    text: str
    kind: str                       # call-to-action | say | subject | form
    delivered: bool | None          # None: not checkable from the text
    how: str = ""


@dataclass
class AsksReport:
    asks: list[Ask] = field(default_factory=list)

    def tally(self, *kinds: str) -> tuple[int, int]:
        """(delivered, checked) over the asks of ``kinds``."""
        chosen = [a for a in self.asks if a.kind in kinds]
        return sum(1 for a in chosen if a.delivered), len(chosen)

    @property
    def not_checkable(self) -> int:
        return sum(1 for a in self.asks if a.delivered is None)


def _sentence_windows(script: str) -> list[set[str]]:
    sents = [s for s in re.split(r"(?<=[.!?])\s+", script.strip()) if s.strip()]
    words = [{_bare(t) for t in _TOKEN.findall(s)} for s in sents]
    return [set().union(*words[i:i + 3]) for i in range(len(words))] or [set()]


def _call_to_action(ask: str, script: str, end_cta: frozenset[str]) -> Ask:
    parts = [p for p in CTA_PARTS if _PART_IN_ASK[p].search(ask)]
    if end_cta and set(parts) <= end_cta:
        return Ask(ask, "call-to-action", True, f"the ticked end_cta {sorted(end_cta)} covers {parts or 'it'}")
    missing = [p for p in parts if not _PART_IN_SCRIPT[p].search(script)]
    if parts and not missing:
        return Ask(ask, "call-to-action", True, f"the script says {parts}")
    clip = f"; end_cta {sorted(end_cta)} lacks {sorted(set(parts) - end_cta)}" if end_cta else "; no end_cta ticked"
    return Ask(ask, "call-to-action", False, f"the script never says {missing or parts}{clip}")


def asks_delivered(must_include: list[str], script: str, end_cta: list[str] | None = None) -> AsksReport:
    """Each must-include ask, sorted into its kind and checked against ``script`` where the text can show it."""
    ticked = frozenset(str(p).lower() for p in (end_cta or []))
    script_words = {_bare(t) for t in _TOKEN.findall(script)}
    windows = _sentence_windows(script)
    report = AsksReport()
    for ask in (a.strip() for a in must_include if isinstance(a, str) and a.strip()):
        if _CTA_ASK.search(ask):
            report.asks.append(_call_to_action(ask, script, ticked))
            continue
        say = _SAY_ASK.match(ask)
        if say and content_words(say.group(2)):
            needed = content_words(say.group(2))
            hit = any(set(needed) <= window for window in windows)
            report.asks.append(Ask(ask, "say", hit, f"needs {needed} within three sentences"))
            continue
        needed = content_words(ask, drop_generic=True)
        if say or _FORM_ASK.search(ask) or not needed:
            report.asks.append(Ask(ask, "form", None, "about form, length, structure or research: left to the judges"))
            continue
        found = [w for w in needed if w in script_words]
        report.asks.append(Ask(ask, "subject", len(found) >= math.ceil(len(needed) * 2 / 3),
                               f"names {len(found)} of {needed}"))
    return report
