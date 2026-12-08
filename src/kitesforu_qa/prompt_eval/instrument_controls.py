"""The synthetic controls each script instrument must separate before its measurements on real outputs count.

Every control is written for the test (this repo is public): a text the instrument must flag and one it must pass.
``instruments`` runs them first, in the same run as the measurements, and refuses to report when one does not
separate. The tests import the same list, so a control cannot drift between the two.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .arithmetic_claims import wrong_sums
from .asks_delivered import asks_delivered
from .dangling_references import dangling_references
from .terms_before_meaning import terms_before_meaning


@dataclass(frozen=True)
class Control:
    instrument: str
    name: str
    holds: Callable[[], bool]


def _flags(text: str, audience: str = "") -> list[str]:
    return terms_before_meaning(text, audience).unexplained


CONTROLS: tuple[Control, ...] = (
    Control("terms", "unexplained acronyms flag NIST, CISA and FIPS 203",
            lambda: _flags("NIST and CISA both published guidance. FIPS 203 replaces the old exchange.")
            == ["NIST", "CISA", "FIPS 203"]),
    Control("terms", "a meaning given with 'called' flags nothing",
            lambda: _flags("A US government lab that sets technical standards, called NIST, published a new rule.")
            == []),
    Control("terms", "a description first and the name after ('That's ballast.') flags nothing",
            lambda: _flags("The crew tips a sack of sand over the side to climb faster. That's ballast.") == []),
    Control("terms", "a meaning in the very next sentence flags nothing",
            lambda: _flags("Banks rely on RSA. That's the lock on your card.") == []),
    Control("terms", "named methods flag Mosca's inequality, Grover's algorithm and quadratic",
            lambda: _flags("Mosca's inequality sets the deadline. "
                           "Grover's algorithm buys only a quadratic speedup.")
            == ["Mosca's inequality", "Grover's algorithm", "quadratic"]),
    Control("terms", "what every adult knows flags nothing",
            lambda: _flags("In the US, the NSA and the FBI both use AI on TV.") == []),
    Control("terms", "RSA and RSA-2048 are one term",
            lambda: terms_before_meaning("RSA protects the bank. An RSA-2048 key is long.").merged
            == {"RSA": ["RSA", "RSA-2048"]}),
    Control("terms", "a word of the audience line is known to that audience",
            lambda: _flags("Every team keeps one codebase.") == ["codebase"]
            and _flags("Every team keeps one codebase.", "engineers who work in one codebase all day") == []),
    Control("dangling", "a complete numbered list flags nothing",
            lambda: dangling_references("Encryption does three jobs. Job one: it agrees a key. Job two: it signs. "
                                        "Job three: it scrambles the data.") == []),
    Control("dangling", "'Job three' with no job one or two, and the promise it breaks, are flagged",
            lambda: len(dangling_references("Encryption does three jobs. Job three: it scrambles the data.")) == 2),
    Control("asks", "two spoken asks the script never says are both missed",
            lambda: asks_delivered(["Say the city's figures are estimates", "Tell listeners to check their own meter"],
                                   "Here is the news. That is all for today.").tally("say") == (0, 2)),
    Control("asks", "the same two asks said in other words are both delivered",
            lambda: asks_delivered(["Say the city's figures are estimates", "Tell listeners to check their own meter"],
                                   "Every figure the city gave is an estimate. Before you worry, check your own "
                                   "meter.").tally("say") == (2, 2)),
    Control("asks", "a ticked end_cta delivers 'subscribe and share'",
            lambda: asks_delivered(["Subscribe and share it with a friend"], "That is the story.",
                                   ["subscribe", "share"]).tally("call-to-action") == (1, 1)),
    Control("asks", "with no end_cta ticked and nothing said, 'subscribe and share' is missed",
            lambda: asks_delivered(["Subscribe and share it with a friend"], "That is the story.",
                                   []).tally("call-to-action") == (0, 1)),
    Control("arithmetic", "'2049 = 7 x 11' is flagged",
            lambda: len(wrong_sums("So the public number is 2049 = 7 x 11.")) == 1),
    Control("arithmetic", "'30 + 10 years means start 20 years before' is flagged",
            lambda: len(wrong_sums("Secret for 30 + 10 years means you start 20 years before.")) == 1),
    Control("arithmetic", "'thirty plus ten is twenty' is flagged",
            lambda: len(wrong_sums("Thirty plus ten is twenty.")) == 1),
    Control("arithmetic", "'30 years + 10 years = 50 years' is flagged, once",
            lambda: len(wrong_sums("30 years + 10 years = 50 years.")) == 1),
    Control("arithmetic", "'17 x 23 = 391' passes",
            lambda: wrong_sums("Multiply them: 17 x 23 = 391.") == []),
    Control("arithmetic", "the right lead time in words passes",
            lambda: wrong_sums("Add them up: thirty years plus ten years means you start forty years before.") == []),
)


def run_controls(controls: tuple[Control, ...] = CONTROLS) -> list[tuple[Control, bool]]:
    """Each control with whether it held; a control that raises did not hold."""
    results = []
    for control in controls:
        try:
            held = bool(control.holds())
        except Exception:  # noqa: BLE001 - a control that crashes is a control that did not separate
            held = False
        results.append((control, held))
    return results


def render_controls(results: list[tuple[Control, bool]]) -> str:
    held = sum(1 for _, ok in results if ok)
    lines = [f"controls {held}/{len(results)} held (a measurement counts only when its instrument's controls hold)"]
    lines += [f"  {'held  ' if ok else 'FAILED'} {c.instrument:<10} {c.name}" for c, ok in results]
    return "\n".join(lines) + "\n"
