"""How often two labellers give the same unit the same label: the per-unit agreement rate and Cohen's kappa.

Kappa is (observed - expected) / (1 - expected), where expected is the agreement two labellers with the same label
frequencies would reach by chance. It is undefined (None) when chance alone agrees on every unit, as when both
labellers give every unit one and the same label. Every figure carries its n: a kappa over a few dozen units moves a
lot with one unit.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Agreement:
    n: int
    agreed: int
    kappa: float | None

    @property
    def rate(self) -> float | None:
        return self.agreed / self.n if self.n else None


def label_agreement(first: Sequence[str], second: Sequence[str]) -> Agreement:
    """The agreement of two labellers over the same units, given in the same order."""
    if len(first) != len(second):
        raise ValueError(f"the two labellers labelled {len(first)} and {len(second)} units; agreement needs the same")
    n = len(first)
    if n == 0:
        return Agreement(0, 0, None)
    agreed = sum(1 for a, b in zip(first, second, strict=True) if a == b)
    counts_a, counts_b = Counter(first), Counter(second)
    expected = sum(counts_a[label] * counts_b[label] for label in counts_a) / (n * n)
    observed = agreed / n
    kappa = None if expected >= 1.0 else (observed - expected) / (1.0 - expected)
    return Agreement(n, agreed, kappa)
