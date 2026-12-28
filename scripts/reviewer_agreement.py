#!/usr/bin/env python3
"""How often does each AI reviewer choose what real people chose? ($0: it reads files and calls nothing.)

An AI reviewer that disagrees with people is steering the product away from them, however sensible it sounds. This
compares each reviewer's scores with pairs that PEOPLE already decided.

    python3 scripts/reviewer_agreement.py --people pairs.json --reviews reviews.json

pairs.json    [{"preferred": "piece-a", "over": "piece-b", "who": "founder | viewers | ...", "why": "their words"}]
reviews.json  [{"reviewer": "sofia-creator", "piece": "piece-a", "score": 4.2}]  one or more per reviewer and piece

``who`` names a person or people. A model's opinion is refused there: a reviewer checked against another model is an
echo. This repo is public, so both files stay outside it when they describe a real person's piece.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

#: Fewer decided pairs than this say nothing about a reviewer: five heads in a row happen by luck 1 time in 32.
ENOUGH_PAIRS = 8
#: A reviewer agreeing with people less often than this is not one to steer by.
TRUSTED_SHARE = 0.75

_A_MODEL = re.compile(
    r"\b(ai|a\.i\.|llms?|(language |ai )model|(chat)?gpt[\w.-]*|openai|gemini|claude|anthropic"
    r"|sonnet|opus|haiku|fable|grok|llama|mistral|personas?|hero (users?|critics?|panel))\b",
    re.IGNORECASE,
)
_PERSONAS_DIR = Path(__file__).resolve().parent.parent / "hero_users" / "personas"


class EvidenceError(ValueError):
    """The human evidence or the reviews cannot be used as given."""


def _is_a_model(who: str) -> bool:
    """Whether ``who`` names a model or one of our own personas. A person's job ("a film critic") is a person."""
    return bool(_A_MODEL.search(who)) or who.lower() in {p.stem for p in _PERSONAS_DIR.glob("*.yaml")}


def human_pairs(rows: Iterable[dict[str, Any]]) -> list[tuple[str, str]]:
    """The (preferred, over) pairs people decided. Raises on a pair a model decided, or two that contradict."""
    pairs: list[tuple[str, str]] = []
    for row in rows:
        better, worse, who = (str(row.get(k) or "").strip() for k in ("preferred", "over", "who"))
        if not better or not worse or better == worse:
            raise EvidenceError(f"a pair needs two different pieces: {row}")
        if not who or _is_a_model(who):
            raise EvidenceError(f"'who' must name the person or people who chose, got {who!r}")
        if (worse, better) in pairs:
            raise EvidenceError(f"people chose both ways between {better} and {worse}: settle it before using it")
        if (better, worse) not in pairs:
            pairs.append((better, worse))
    if not pairs:
        raise EvidenceError("no human pairs: there is nothing to check a reviewer against")
    return pairs


def mean_scores(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Each reviewer's mean score for each piece."""
    seen: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        score = row.get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
            raise EvidenceError(f"a review needs a number for its score: {row}")
        seen[str(row["reviewer"])][str(row["piece"])].append(float(score))
    return {r: {p: sum(s) / len(s) for p, s in pieces.items()} for r, pieces in seen.items()}


def agreement(pairs: list[tuple[str, str]], scores: dict[str, float]) -> dict[str, Any]:
    """One reviewer against the people: agreed, disagreed and tied pairs, the pairs it never scored, and a verdict.
    A tie is not agreement: a reviewer that scores everything alike has chosen nothing."""
    scored = [(b, w) for b, w in pairs if b in scores and w in scores]
    agreed = sum(scores[b] > scores[w] for b, w in scored)
    wrong = [f"{w} over {b}" for b, w in scored if scores[b] < scores[w]]
    share = agreed / len(scored) if scored else None
    if len(scored) < ENOUGH_PAIRS:
        verdict = "too few pairs to say"
    else:
        verdict = "chooses like people" if share >= TRUSTED_SHARE else "does not choose like people"
    return {"pairs": len(scored), "agreed": agreed, "tied": len(scored) - agreed - len(wrong), "disagreed": wrong,
            "not_scored": len(pairs) - len(scored), "share": share, "verdict": verdict}


def report(people: Iterable[dict[str, Any]], reviews: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Every reviewer against the same human pairs."""
    pairs = human_pairs(people)
    scores = mean_scores(reviews)
    if not scores:
        raise EvidenceError("no reviews to check")
    return {reviewer: agreement(pairs, scores[reviewer]) for reviewer in sorted(scores)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--people", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = report(json.loads(args.people.read_text()), json.loads(args.reviews.read_text()))
    except (EvidenceError, KeyError, OSError, json.JSONDecodeError) as e:
        print(f"reviewer_agreement: {e}", file=sys.stderr)
        return 2
    for reviewer, r in result.items():
        print(f"{reviewer}: agreed with people on {r['agreed']} of {r['pairs']} pairs"
              f" ({r['tied']} tied, {r['not_scored']} not scored): {r['verdict']}")
        for line in r["disagreed"]:
            print(f"    chose {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
