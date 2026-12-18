"""Restatement, defined once: a turn restates when its main point was already made earlier in the piece.

Every labeller applies this definition, word for word: a judge model reads it in its packet, and a hand label
follows it.

- The unit is the turn, numbered from 1 in the order it is heard: a dialogue's line; a written text's paragraph;
  or, when the text is one paragraph, as a transcript is, its sentence.
- A turn RESTATES when its main point was already made earlier in the piece, in the same words or in other words.
  It names the earlier turn or turns that made that point.
- A first statement never restates. The earliest turn that makes a point is NEW, however often the point comes back
  later; turn 1 is never a restatement.
- New teaching that serves the thesis does not restate. A new fact, step, example, cause, consequence or name is NEW,
  even when it supports the main point.
- A turn that is part restatement and part new teaching is HALF. It names the earlier turn or turns it repeats.
- The single close is reported apart: the one closing passage that ends the piece by summing it up, one turn or a
  run of adjacent turns, is CLOSE.
- The spoken asks are reported apart: a turn that delivers something the request asked to be said, such as a
  disclaimer, a call to action or a sign-off, is ASK.
- Every other turn is NEW.

The restating share is the words in RESTATES turns over every word of the piece; the share with half-new turns adds
the HALF turns' words. CLOSE and ASK words are counted and reported apart, never as restating.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .fixtures import Output
from .length_budget import word_count
from .terms_before_meaning import sentences

DEFINITION = __doc__
NEW, RESTATES, HALF, CLOSE, ASK = "new", "restates", "half", "close", "ask"
LABELS = (NEW, RESTATES, HALF, CLOSE, ASK)
#: A label that repeats an earlier point, and so must name the earlier turn it repeats.
REPEATS_EARLIER = frozenset({RESTATES, HALF})
#: The labeller's name in a packet and the manifest; a labeller is not a hero-user persona.
LABELLER = "Restatement labeller"
#: What a judge model is told it is, before its packet. The definition itself is in the packet.
LABELLER_ROLE = (
    "You are a restatement labeller. You label every numbered turn of one script under the written definition "
    "in the packet, and nothing else: you are not the script's audience and not its critic, so you never rank it, "
    "score it or say whether it is good. Apply the definition exactly as written, turn by turn, and reply with the "
    "JSON the packet asks for."
)


class TurnLabelError(ValueError):
    """A set of turn labels that does not follow the definition."""


@dataclass(frozen=True)
class Turn:
    """One numbered turn: what a labeller reads, and the words it weighs."""

    number: int
    speaker: str | None
    text: str

    @property
    def words(self) -> int:
        return word_count(self.text)


@dataclass(frozen=True)
class TurnLabel:
    turn: int
    label: str
    earlier: tuple[int, ...]
    why: str


def numbered_turns(output: Output) -> list[Turn]:
    """``output``'s turns under the definition: dialogue lines; else paragraphs; else one paragraph's sentences."""
    if output.text is None:
        return [Turn(i, speaker, line) for i, (speaker, line) in enumerate(output.lines, start=1)]
    paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n", output.text) if p.strip()]
    units = paragraphs if len(paragraphs) > 1 else sentences(" ".join(output.text.split()))
    return [Turn(i, None, unit) for i, unit in enumerate(units, start=1)]


def _turn_number(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def read_turn_labels(raw: object, turns: int) -> tuple[TurnLabel, ...]:
    """One label per turn 1..``turns``, in turn order, checked against the definition; :class:`TurnLabelError` names
    every rule a set breaks. The one reader of every labeller's labels, model or hand."""
    if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
        raise TurnLabelError("turns must be a list of objects, one per turn")
    problems: list[str] = []
    seen: set[int] = set()
    by_turn: dict[int, TurnLabel] = {}
    for item in raw:
        number = _turn_number(item.get("turn"))
        if number is None or not 1 <= number <= turns:
            problems.append(f"turn {item.get('turn')!r} is not a turn number from 1 to {turns}")
            continue
        if number in seen:
            problems.append(f"turn {number} is labelled twice")
            continue
        seen.add(number)
        label = str(item.get("label", "")).strip().lower()
        if label not in LABELS:
            problems.append(f"turn {number}: label {item.get('label')!r} is not one of {list(LABELS)}")
            continue
        earlier_raw = item.get("earlier") or []
        earlier = [_turn_number(e) for e in earlier_raw] if isinstance(earlier_raw, list) else [None]
        if any(e is None or not 1 <= e < number for e in earlier):
            problems.append(f"turn {number}: earlier must list turns before it, got {earlier_raw!r}")
            continue
        if label in REPEATS_EARLIER and not earlier:
            problems.append(f"turn {number} is labelled {label} but names no earlier turn it repeats"
                            + (" (turn 1 is a first statement, never a restatement)" if number == 1 else ""))
            continue
        why = item.get("why")
        if not isinstance(why, str) or not why.strip():
            problems.append(f"turn {number}: why must be a one-line reason")
            continue
        by_turn[number] = TurnLabel(number, label, tuple(e for e in earlier if e is not None), why.strip())
    missing = [n for n in range(1, turns + 1) if n not in seen]
    if missing:
        problems.append(f"turns {missing} have no label")
    closes = [n for n, t in sorted(by_turn.items()) if t.label == CLOSE]
    if closes and closes != list(range(closes[0], closes[-1] + 1)):
        problems.append(f"the close is one passage, but turns {closes} are labelled close")
    if problems:
        raise TurnLabelError("; ".join(problems))
    return tuple(by_turn[n] for n in range(1, turns + 1))


@dataclass(frozen=True)
class RestatingShare:
    """Words by label over one or more labelled scripts."""

    words: int
    restating: int
    half: int
    close: int
    ask: int

    @property
    def restating_share(self) -> float:
        return self.restating / self.words if self.words else 0.0

    @property
    def with_half_share(self) -> float:
        return (self.restating + self.half) / self.words if self.words else 0.0

    @property
    def close_share(self) -> float:
        return self.close / self.words if self.words else 0.0

    @property
    def ask_share(self) -> float:
        return self.ask / self.words if self.words else 0.0

    def __add__(self, other: RestatingShare) -> RestatingShare:
        return RestatingShare(self.words + other.words, self.restating + other.restating, self.half + other.half,
                              self.close + other.close, self.ask + other.ask)


def restating_share(turn_words: Sequence[int], labels: Sequence[str]) -> RestatingShare:
    """The words each label holds in one script, from its turns' word counts and their labels, in turn order."""
    if len(turn_words) != len(labels):
        raise TurnLabelError(f"{len(labels)} label(s) for {len(turn_words)} turn(s)")
    held = dict.fromkeys(LABELS, 0)
    for words, label in zip(turn_words, labels, strict=True):
        held[label] += words
    return RestatingShare(words=sum(turn_words), restating=held[RESTATES], half=held[HALF], close=held[CLOSE],
                          ask=held[ASK])
