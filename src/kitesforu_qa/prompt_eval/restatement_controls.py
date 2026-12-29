"""Two synthetic scripts that every restatement run labels beside its real outputs, as its positive control.

Both explain why bread dough rises, in about 400 words and ten turns, and are invented for this public repo: no real
script, person or job. The restated control states its thesis in turn 1 and restates it in four later turns, about
40% of its words; the all-new control states it once and every later turn teaches something new. A labeller's
restating shares count only when its restated control scores above its all-new control in the same run. Each turn
carries its hand label under :mod:`.restatement`'s definition, with its one-line reason.
"""
from __future__ import annotations

from dataclasses import dataclass

from .fixtures import Output
from .restatement import NEW, RESTATES, TurnLabel
from .rows import EvalRow, Length

ROW_ID = "restatement-control-bread-rises"
RESTATED_ARM = "restated-control"
ALL_NEW_ARM = "all-new-control"
ARMS = (RESTATED_ARM, ALL_NEW_ARM)
SAMPLE = "1"
SPEAKER = "Narrator"

ROW = EvalRow(
    id=ROW_ID,
    group="long-solo",
    format="solo explainer",
    length=Length(seconds=180.0),
    topic="Explain why bread dough rises, in about three minutes, for someone who has never baked.",
    who_it_is_for="A curious adult who has never baked bread, listening once without a screen.",
    door="podcasts",
    preferences={"duration_min": 3.0, "style": "Explainer", "language": "en-US", "format": "solo_narration"},
    typical_judges=(),
    expert_judges=(),
    source_job="",
    notes="Synthetic restatement control, written for the test.",
)


@dataclass(frozen=True)
class ControlTurn:
    text: str
    label: str
    why: str
    earlier: tuple[int, ...] = ()


_YEAST = ("Yeast is a fungus, a single cell too small to see. A spoonful of dried yeast holds billions of them, "
          "asleep. Warm water wakes them, and they go looking for food, which in dough is the sugar locked inside "
          "the flour.")
_GLUTEN = ("The net is called gluten. Two proteins in wheat flour meet water and link into long, stretchy strands. "
           "Kneading lines those strands up into thin sheets, which is why dough turns from shaggy to smooth and "
           "springs back when you poke it.")
_WARMTH = ("Warmth sets the pace. Yeast works fastest at about the temperature of a warm kitchen, around "
           "twenty-five to thirty degrees. In a cold fridge it slows to a crawl, which is why some bakers leave dough "
           "there overnight.")
_OVEN = ("The oven gives one last push. Heat makes the trapped gas expand quickly, so the loaf jumps in size during "
         "its first minutes inside. Bakers call this oven spring.")

RESTATED: tuple[ControlTurn, ...] = (
    ControlTurn("Bread rises for one simple reason: tiny living yeast cells breathe out gas, and a stretchy net in "
                "the dough catches that gas like a balloon. Hold on to that picture of a balloon, because everything "
                "in a loaf comes back to it.",
                NEW, "the first statement of the thesis: yeast gas caught by a stretchy net"),
    ControlTurn(_YEAST, NEW, "new teaching: what yeast is and what it eats"),
    ControlTurn("So, to say it again, the rise is just gas. The yeast breathes it out, the dough holds it in, and the "
                "loaf swells like a balloon being blown up. That is the whole trick, and it is worth repeating "
                "because it really is that simple.",
                RESTATES, "says turn 1's gas-in-a-balloon point again and adds nothing", (1,)),
    ControlTurn(_GLUTEN, NEW, "new teaching: gluten is the net, and kneading builds it"),
    ControlTurn("Which brings us back to the main point. Yeast makes the gas, gluten traps the gas, and that is why "
                "bread rises. Gas from the yeast, caught by the gluten, blowing the dough up like a balloon. Nothing "
                "more than that.",
                RESTATES, "turn 1's thesis once more, with turn 4's name for the net", (1, 3)),
    ControlTurn(_WARMTH, NEW, "new teaching: temperature sets how fast the yeast works"),
    ControlTurn("Put simply, it all comes down to the gas and the net that catches it. The yeast puts the gas in, the "
                "gluten keeps it from escaping, and the loaf grows. If you forget everything else, remember that the "
                "rise is trapped gas.",
                RESTATES, "the same gas-and-net point a fourth time", (1, 3, 5)),
    ControlTurn(_OVEN + " Then the heat kills the yeast and sets the crumb, and the rising stops for good.",
                NEW, "new teaching: oven spring, and why the rise ends"),
    ControlTurn("And again, notice that even in the oven the story is the same: gas inside a stretchy net, growing "
                "like a balloon. The heat only blows the balloon up faster. Gas, held by gluten. That is how bread "
                "rises.",
                RESTATES, "maps turn 8 back onto turn 1's balloon and adds nothing new", (1, 8)),
    ControlTurn("One more practical point. Salt slows yeast down, so never pour salt straight onto the yeast when you "
                "mix. Put the salt in with the flour, and add the yeast on the other side of the bowl.",
                NEW, "new teaching: salt slows yeast, so keep them apart when mixing"),
)

ALL_NEW: tuple[ControlTurn, ...] = (
    ControlTurn("Bread rises because tiny living yeast cells breathe out gas, and a stretchy net in the dough catches "
                "that gas like a balloon. Each part of that sentence hides its own small story, so take them one at "
                "a time.",
                NEW, "the first statement of the thesis"),
    ControlTurn(_YEAST, NEW, "new teaching: what yeast is and what it eats"),
    ControlTurn("Flour does not hand that sugar over freely. Most of it is starch, long chains of sugar stuck "
                "together. Enzymes in the flour, switched on by water, snip those chains into small sugars the yeast "
                "can eat.",
                NEW, "new teaching: enzymes turn starch into sugar the yeast can eat"),
    ControlTurn("As the yeast eats, it breathes out two things: carbon dioxide gas and a little alcohol. The gas lifts "
                "the loaf. The alcohol mostly bakes away later, but it leaves behind much of the smell of fresh "
                "bread as it bakes.",
                NEW, "new teaching: what the yeast gives off, gas and alcohol"),
    ControlTurn(_GLUTEN, NEW, "new teaching: gluten is the net, and kneading builds it"),
    ControlTurn("Each bubble of gas pushes on the gluten sheets around it, and the sheets stretch instead of tearing. "
                "Thousands of these small balloons form at once. When you slice a finished loaf, the holes you see are "
                "where those balloons were.",
                NEW, "new teaching: how one bubble stretches the net, and what it leaves behind"),
    ControlTurn(_WARMTH, NEW, "new teaching: temperature sets how fast the yeast works"),
    ControlTurn("Salt pulls the other way. It slows yeast down and tightens the gluten, so salted dough rises more "
                "slowly but holds its shape better. That is why a recipe tells you to keep the salt away from the yeast "
                "when you first mix.",
                NEW, "new teaching: what salt does to yeast and gluten"),
    ControlTurn(_OVEN + " A baker slashes the top of the loaf with a blade to give it room to happen.",
                NEW, "new teaching: oven spring, and why loaves are slashed"),
    ControlTurn("Then the heat ends the rise. At around sixty degrees the yeast dies, the starch swells and sets, and "
                "the gluten firms up. The soft foam of the dough becomes the fixed crumb of the bread.",
                NEW, "new teaching: what heat does to end the rise; it sums nothing up"),
)

SCRIPTS = {RESTATED_ARM: RESTATED, ALL_NEW_ARM: ALL_NEW}


def is_control(row_id: str, arm: str) -> bool:
    """Whether ``arm`` on ``row_id`` is one of the two controls."""
    return row_id == ROW_ID and arm in ARMS


def control_outputs() -> list[Output]:
    """The two controls as outputs of their own arms on :data:`ROW`."""
    return [Output(arm=arm, row_id=ROW_ID, sample=SAMPLE, lines=tuple((SPEAKER, turn.text) for turn in turns))
            for arm, turns in SCRIPTS.items()]


def hand_labels(arm: str) -> tuple[TurnLabel, ...]:
    """The hand label of control ``arm``'s turns."""
    return tuple(TurnLabel(i, turn.label, turn.earlier, turn.why) for i, turn in enumerate(SCRIPTS[arm], start=1))
