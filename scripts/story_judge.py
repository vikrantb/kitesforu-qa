#!/usr/bin/env python3
"""STORY JUDGE — an independent, deliberately harsh critic for what the listener actually HEARS.

FOUNDER, 2026-08-12, on jobs ``dc785764`` ("The Secret Affair") and ``6e38e036``:

    "this is such a pointless bits of words ... ask an unbiased independent LLM and you will see
     how pathetic this is. give it advise not to just give us good feedback, but give critical if
     needed."

    "it is NOT the voice or dialogs or expression, it is purely WHAT AM I LISTENING ... you need to
     really work on all genres and styles and types and ensure that we create engaging and really
     good content what the user expects not junk pile of words and dialogues"

So this judge scores **substance only**. Voice, TTS expressiveness, music, pacing and visuals are
explicitly OUT OF SCOPE — they are graded elsewhere (``audio_quality_judge.py``, the visual gates).
The question here is the one the founder asked: *as a piece of writing, is this worth listening to,
and does it deliver what the user asked for?*

WHY A DIFFERENT MODEL FAMILY. A script graded by a model of the family that wrote it is an echo
chamber (`peer-session-collaboration.md`: "you share the same model, so a naive review is an
echo"). The producer routes script writing across three families and records the writer on the
job doc (`kitesforu_qa.script_writer`), so the rule is ENFORCED, for every reviewer, before any
model call: ``judge_job`` raises :class:`SameFamilyJudge` when the judge model's family wrote any
of the script's text, or when the doc names no writer to compare against. This judge calls
**Gemini on Vertex** or an **OpenAI** model (``call_judge``). Without ``--model`` a job is judged by
the first of ``JUDGE_MODELS`` whose family wrote none of its script, so a script a Google model
wrote goes to gpt-5.4-mini rather than being graded by its own family or by no one.

ANTI-SYCOPHANCY IS THE WHOLE DESIGN, not a line in the prompt:
  * the judge never sees the topic's marketing framing as praise, only as a CONTRACT to check;
  * it is told a review that agrees to be agreeable is a FAILED review;
  * it must name ONE most-damaging defect, and scores are anchored so 5 = "competent but forgettable"
    rather than the usual LLM 8-out-of-10 default;
  * it is asked what a listener DOES at 10 seconds in — the only question that predicts a skip;
  * praise sandwiches are banned; defects come FIRST and the verdict LAST.

GENRE AWARENESS. A horror short and a how-to explainer fail in different ways, so the rubric is
selected per content type instead of one flat list. Every rubric además carries the two axes the
founder's complaint is really about, for EVERY genre:
  * ``purpose_fulfillment`` — did it deliver what the TITLE/TOPIC promised the user? (job 6e38e036
    promised "Seductive Secrets of Halloween's Darkest Spirits" — a listicle framing — and
    delivered a fiction vignette. The user did not get what they asked for.)
  * ``substance`` — is there anything here, or is it atmosphere with no content?

COST: **two** calls per judged job — ``classify()`` then ``call_judge()``, both from ``judge_job``
(~$0.001 together on Gemini Flash). A script a Google model wrote makes them on gpt-5.4-mini, whose
$0.75/$4.50 per 1M tokens is 2.5x Flash's input and 1.8x its output. The header said "one" until the #172 cost lens counted them; it
was stale, not a new cost. This is a T2 judgment tier on an EXISTING artifact — no generation, no
re-render. Reuses the persisted ``outputs.script`` and never creates a job (test-cost ladder). A job
the model-family rule refuses, and every ``--dry-run``, stops before ``classify()`` and costs nothing.

``--persona`` swaps the default ``CRITIC_PERSONA`` (1179 chars) for a rendered hero-user brief and
so grows the judge prompt: measured 2026-09-01 with ``len(load_persona(name))`` over every YAML in
``hero_users/personas/`` — maya +206 tok, elena +211, marcus +254, aarav +328, priya +342, sofia
+409, nadia +620, i.e. +6% to +18% of one Flash prompt, about +$0.0002 per judged job at list
price. Omitting the flag is byte-identical to before.

Worth knowing before anyone optimises the input side: ``call_judge`` sets ``maxOutputTokens: 8000``,
and a response that fills it costs ~$0.020 at output rates — roughly 100x the persona delta. Output
is the lever here, not the brief.

USAGE
    python3 scripts/story_judge.py <job_id> [<job_id> ...]        # judge persisted scripts
    python3 scripts/story_judge.py --all-recent 20                # sweep the fleet
    python3 scripts/story_judge.py <job_id> --model gemini-2.5-pro
    python3 scripts/story_judge.py <job_id> --persona nadia-story-listener --dry-run   # the brief, $0
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

# This tree's `src`, never an installed copy (as acceptance_gate.py does).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from kitesforu_qa.model_replies import (  # noqa: E402
    ModelCallError,
    openai_chat_reply,
    parse_json_reply,
    vertex_gemini_reply,
)
from kitesforu_qa.script_writer import model_family, script_writers  # noqa: E402

PROJECT = "kitesforu-dev"
#: The judge's own family is checked against the script writer's on every job (``same_family_refusal``).
DEFAULT_JUDGE_MODEL = "gemini-2.5-flash"
#: The judges ``call_judge`` has a door for, one per family, in the order a job without ``--model`` tries them: the
#: first whose family wrote none of the script judges it.
JUDGE_MODELS = (DEFAULT_JUDGE_MODEL, "gpt-5.4-mini")
#: The judge's output cap on either door. A reasoning model's thinking is billed inside it, as Gemini's is.
JUDGE_MAX_OUTPUT_TOKENS = 8000

# ── The critic persona ─────────────────────────────────────────────────────────────
# A named human with taste and a reason to be hard to please. A persona outperforms "you are a
# helpful assistant" because it gives the model a stake: this one loses something (their time,
# their audience's trust) when the piece is mediocre.
CRITIC_PERSONA = """\
You are RUTH KELLER, a commissioning editor with 22 years in audio drama and narrative podcasting.
You have killed more scripts than you have greenlit. You are respected because you are RIGHT, not
because you are kind. Writers seek you out precisely because you tell them the thing their friends
will not.

Your standard: a listener has thousands of alternatives one thumb-swipe away. A piece earns its
runtime or it does not exist. "Nicely written" is not a pass — plenty of beautifully-worded pieces
are about nothing, and those are the ones you kill fastest, because good sentences disguise an
empty premise and waste everyone's time.

HOW YOU REVIEW:
- Defects FIRST. Verdict LAST. Never a praise sandwich.
- A review that agrees to be agreeable is a FAILED review. If you find yourself being encouraging,
  stop and ask what you are avoiding saying.
- You are not scoring effort or craft-in-isolation. You are scoring: would a real person keep
  listening, and did they get what they came for?
- You quote the text when you criticise it. A criticism without a quote is an opinion.
- You never soften a score to be fair to the writer. The audience does not grade on a curve.
"""

SCORING_ANCHORS = """\
SCORING ANCHORS — use the full range. Most published work is a 5. Do NOT cluster at 7-8.
  1-2  Broken. Incoherent, or actively wastes the listener's time.
  3-4  Weak. Recognisable competence, nothing that would make anyone stay or share.
  5    Competent but FORGETTABLE. Nothing wrong; no reason to exist. This is the default.
  6-7  Good. One real strength that a listener would notice.
  8    Genuinely strong. A listener would finish it and remember one thing.
  9-10 Exceptional. A listener would send it to someone. Reserve this; almost nothing earns it.
"""

# ── Genre-aware rubrics ────────────────────────────────────────────────────────────
# Two axes are UNIVERSAL because they are the founder's actual complaint, and they are appended to
# every rubric below rather than living in only one.
_UNIVERSAL = [
    ("purpose_fulfillment",
     "Did this deliver what the TITLE and TOPIC promised the user? If the title frames a listicle "
     "or an explainer and the body is a fiction vignette (or vice versa), this is a severe failure "
     "no matter how good the prose is — the user did not get the thing they asked for."),
    ("substance",
     "Is there actually CONTENT here, or is it atmosphere, mood and texture with nothing underneath? "
     "Strip the adjectives and sensory detail: what remains? If almost nothing remains, say so."),
    ("engagement_at_10s",
     "Concretely: what does a real listener DO ten seconds in — keep listening, or swipe? Answer as "
     "a prediction about behaviour, not a compliment about the writing."),
]

_FICTION = [
    ("premise_clarity",
     "Within the first two beats, does the listener know WHO wants WHAT and what stands in the way? "
     "Name them from the text, or state that they are absent."),
    ("stakes",
     "What is actually at risk, and is it established ON SCREEN rather than merely implied by genre "
     "furniture? 'Something bad might happen' is not stakes."),
    ("escalation",
     "Does each beat raise pressure over the one before, or are the beats interchangeable mood "
     "fragments that could be reordered without loss? Test it: could you swap beats 2 and 4?"),
    ("turn_or_reveal",
     "Is there a genuine turn — a moment where the listener's understanding changes? Where is it?"),
    ("payoff",
     "Does the ending ANSWER the question the opening raised, or does it withhold/elide the climax "
     "and cut away? An artful fade where the payoff should be is the most common way these fail."),
    ("character_specificity",
     "Are these people, or are they positions in a scene? Could you describe either one to a friend?"),
    ("dialogue_earns_its_place",
     "Does each spoken line do work (reveal, advance, complicate), or is it atmosphere in quotes?"),
    ("originality",
     "Have you heard this exact piece a hundred times? Name the cliché if so."),
]

_INFORMATIONAL = [
    ("does_it_teach",
     "Name specifically what a listener KNOWS after this that they did not know before. If you "
     "cannot name at least two concrete things, the piece failed regardless of how it reads."),
    ("claim_density",
     "How many real, checkable claims per minute? Restating the topic in fresh words is not a claim."),
    ("evidence_and_specificity",
     "Are there numbers, names, dates, mechanisms — or only abstractions and vibes?"),
    ("structure",
     "Is there a spine a listener can follow, or is it a list of adjacent thoughts?"),
    ("takeaway",
     "Is there ONE thing worth repeating to a colleague tomorrow? Quote it, or state that none exists."),
    ("misleading_or_padding",
     "Flag padding, throat-clearing, and any claim stated with more confidence than it has earned."),
]

_NARRATIVE_NONFICTION = [
    ("hook", "Does the first beat create a real question, or merely announce the topic?"),
    ("through_line", "Is there ONE argument/story carried end to end, or a bundle of loose points?"),
    ("concreteness", "Scenes, people, numbers — or generalities?"),
    ("payoff", "Does the close deliver on the opening's promise?"),
    ("takeaway", "What does the listener carry away? Quote it."),
]

RUBRICS: Dict[str, List[Tuple[str, str]]] = {
    "fiction": _FICTION,
    "informational": _INFORMATIONAL,
    "narrative_nonfiction": _NARRATIVE_NONFICTION,
}

#: What a TITLE promises. A listicle/explainer framing sets an expectation the body must meet.
_PROMISE_INFO = re.compile(
    # A title that OPENS with an interrogative/explanatory frame is promising to explain something.
    # An earlier version only matched "how to", so "How a canal lock lifts a ship" — about as
    # explicit an explainer promise as exists — was read as a story.
    r"^\s*(how|why|what|when|where|the\s+(science|history|story|truth|reason|rise|fall)\s+of|"
    r"\d+\s+\w+|top\s*\d+|inside|explained?)\b"
    r"|\b(guide|explain(ed|er)?|tips?|ways?\s+to|steps?|reasons?\s+why|facts?\s+about|"
    r"secrets?\s+of|lessons?\s+from|habits?|mistakes?|rules?\s+of|beginners?|introduction\s+to|"
    r"basics\s+of|breakdown|deep\s+dive)\b",
    re.I,
)

#: What the SCRIPT actually IS, read from the body rather than the title. This is the primary
#: signal: a piece must be graded as the thing it is, or every score is noise. An earlier version
#: classified from the TITLE alone and sent "The Secret Affair" — a two-hander drama — to the
#: explainer rubric because the word "Secret" matched an informational tell. The judge caught it
#: via ``misclassified``, which is why that field exists, but the scores were wasted.
#: WHY CLASSIFICATION IS A MODEL CALL AND NOT A REGEX.
#: Two deterministic attempts failed on real data and both failed the SAME way — they called
#: everything fiction, which silently graded explainers against a story rubric and produced a fleet
#: of meaningless 1/10 scores:
#:   attempt 1 (title keywords):  "The Secret Affair" -> informational, because "Secret" matched an
#:                                informational tell. The judge caught it via ``misclassified``.
#:   attempt 2 (named speakers):  "How the Panama Canal lifts 50,000-ton ships" -> fiction, because
#:                                a TWO-HOST explainer has named speakers. Format (narration vs
#:                                dialogue) is not content type, and no amount of regex fixes that.
#: So this is one extra Gemini Flash call (~$0.0005) — the cost ladder's rung 2: a cheap model for
#: judgment the deterministic tools cannot make. It is validated by ``--selftest`` against
#: hand-labelled real jobs, so a regression in the classifier is visible rather than silent.
_CLASSIFY_PROMPT = """\
Read this audio transcript and classify it. Answer ONLY with strict JSON.

Definitions:
- "fiction": a made-up STORY. Invented characters in invented situations, a plot, a scene. A
  narrator telling a story counts. Being a drama or a two-hander does NOT matter.
- "informational": its job is to TEACH or EXPLAIN something true about the real world (how a thing
  works, what happened, why something is so). A two-HOST conversational explainer is STILL
  informational — named speakers do not make it fiction.
- "narrative_nonfiction": true events told with story craft (history, reportage, a real person's
  account).

TRANSCRIPT:
---
{transcript}
---

Also judge, from the TITLE ALONE, what a user who clicked it EXPECTED to get:
- "informational" if the title reads as an explainer/listicle/guide/question about the real world
- "story" if it reads as a narrative, drama or fiction piece

TITLE: {title}

{{"form": "fiction|informational|narrative_nonfiction", "promise": "informational|story",
  "confidence": <0-1>, "why": "<12 words>"}}"""


def detect_promise(topic: str) -> str:
    """DEPRECATED regex fallback — see :func:`classify`.

    Kept ONLY as the offline fallback when the classify call fails. On its own it produced a
    THIRD false headline: it defaults any non-interrogative title to "story", so
    "global coffee trade: which countries grow, ship and drink it" read as a story promise and
    the judge dutifully scored purpose_fulfillment 1/10 for delivering an explainer. That inflated
    a fleet "73% purpose mismatch" figure which was an artifact of this regex, not a defect in the
    product. Promise is now decided by the same cheap model call that decides form."""
    return "informational" if _PROMISE_INFO.search(topic or "") else "story"


def classify(transcript: str, topic: str, model: str = DEFAULT_JUDGE_MODEL) -> Tuple[str, str]:
    """(form, promise) from ONE cheap call. Falls back to the regexes on any failure."""
    if not transcript:
        return "narrative_nonfiction", detect_promise(topic)
    res = call_judge(
        _CLASSIFY_PROMPT.format(transcript=transcript[:6000], title=topic or "(untitled)"), model
    ) or {}
    form = str(res.get("form") or "").strip().lower()
    promise = str(res.get("promise") or "").strip().lower()
    return (
        form if form in RUBRICS else "narrative_nonfiction",
        promise if promise in ("informational", "story") else detect_promise(topic),
    )


def detect_form(transcript: str, script: Any = None, model: str = DEFAULT_JUDGE_MODEL) -> str:
    """What the piece ACTUALLY IS, read from its own body by a cheap model. Fail-safe: any error
    returns ``narrative_nonfiction``, the least-opinionated rubric, rather than guessing."""
    if not transcript:
        return "narrative_nonfiction"
    res = call_judge(_CLASSIFY_PROMPT.format(transcript=transcript[:6000]), model)
    form = str((res or {}).get("form") or "").strip().lower()
    return form if form in RUBRICS else "narrative_nonfiction"


def classify_content(topic: str, genre: str, audio_format: str) -> str:
    """DEPRECATED shim — title-only classification. Kept only so an external caller does not
    break; ``judge_job`` uses :func:`detect_form` (body) + :func:`detect_promise` (title)."""
    return "informational" if _PROMISE_INFO.search(topic or "") else "fiction"


def script_to_text(script: Any) -> str:
    """Flatten the persisted script to what a listener actually HEARS, in order."""
    if isinstance(script, str):
        return script.strip()
    if not isinstance(script, dict):
        return ""
    items = script.get("dialogue") or script.get("segments") or script.get("items") or []
    out: List[str] = []
    for it in items:
        if isinstance(it, dict):
            t = it.get("text") or it.get("line") or it.get("content") or ""
            spk = it.get("speaker")
            out.append(f"{spk}: {t}" if spk and spk != "Narrator" else str(t))
        elif isinstance(it, str):
            out.append(it)
    return "\n\n".join(x for x in out if x).strip()


#: Where the hero-user persona files live; the one directory every persona reader here loads from.
PERSONA_DIR = Path(__file__).resolve().parent.parent / "hero_users" / "personas"

# Every key a persona file may declare, by what consumes it. A key in none of the three is one nothing reads, and
# `tests/test_a_hero_persona_can_actually_judge.py` reds on it: a field is rendered, read by named code, or kept here
# with its reason, never carried silently.
#: Interpolated into the critic block by :func:`load_persona`.
_RENDERED_KEYS = ("name", "archetype", "background", "goal", "home_domain", "quality_bar", "error_class",
                  "rejection_triggers", "verdict_question", "register")
#: Read, not rendered, by the named code.
_READ_BY = {
    "harshness": "story_judge.is_typical_persona",
    "surface": "acceptance_gate._surface_note",
}
#: Kept although nothing renders or reads it, each with why. Empty: every key a persona declares is used.
_DELIBERATELY_UNRENDERED: Dict[str, str] = {}


def _persona_spec(name: str) -> Dict[str, Any]:
    """The parsed `hero_users/personas/<name>.yaml`, or a raise that names the file or the valid names."""
    import yaml  # local: the default path must not require PyYAML

    f = PERSONA_DIR / f"{name}.yaml"
    if not f.exists():
        avail = sorted(p.stem for p in PERSONA_DIR.glob("*.yaml"))
        raise FileNotFoundError(f"no persona {name!r} in {PERSONA_DIR} — available: {avail}")
    p = yaml.safe_load(f.read_text()) or {}
    # A persona that parses to a list or a bare scalar used to escape the contract two lines up
    # with `AttributeError: 'list' object has no attribute 'get'`, which never names the file —
    # so a malformed YAML was harder to diagnose than a typo'd name. Found by the #172 code-critic
    # lens. Same failure mode as the FileNotFoundError above, so it gets the same treatment.
    if not isinstance(p, dict):
        raise ValueError(
            f"persona {name!r} at {f} parsed to {type(p).__name__}, not a mapping — "
            f"a persona file must be a YAML mapping of field: value"
        )
    return p


def is_typical_persona(name: str) -> bool:
    """Whether the persona is a typical user (`harshness: typical`): an ordinary person, not an expert critic."""
    return str(_persona_spec(name).get("harshness") or "").strip() == "typical"


def load_persona(name: str) -> str:
    """Render a `hero_users/personas/<name>.yaml` into a critic-persona block.

    WHY THIS EXISTS. `CRITIC_PERSONA` above is one hardcoded reviewer (Ruth Keller, a
    commissioning editor). `kitesforu-qa/hero_users/personas/` holds the routed HERO USERS that
    `.claude/rules/02-done.md` requires for an acceptance review — Sofia for a social short, Aarav
    for audio, Nadia for a story — and there was no way to run one. The judging harness here
    (model call, JSON contract, rubric, anti-sycophancy anchors, report) is the same for any
    reviewer, so this reuses it rather than growing a second judge (rule #19).

    Returns a block in the same shape `CRITIC_PERSONA` occupies, so `build_prompt` is unchanged
    apart from which string it interpolates. Raises FileNotFoundError with the available names —
    a silent fallback to Ruth Keller would make a `--persona` typo look like it worked, which is
    the failure mode that makes a review worthless without announcing itself.
    """
    p = _persona_spec(name)

    def _s(key: str) -> str:
        return str(p.get(key) or "").strip()

    triggers = "\n".join(f"  - {t}" for t in (p.get("rejection_triggers") or []))
    return f"""\
You are {_s('name')}, a real person, not a reviewer: {_s('archetype')}.

{_s('background')}

WHAT YOU WANT: {_s('goal')}
WHAT YOU KNOW BEST: {_s('home_domain')}
YOUR BAR: {_s('quality_bar')}

THE FAILURES YOU NOTICE FIRST:
{_s('error_class')}

YOU REJECT OUTRIGHT WHEN:
{triggers}

THE QUESTION YOU ARE ACTUALLY ANSWERING: {_s('verdict_question')}

HOW YOU TALK:
{_s('register')}

You see ONLY the artifact and the brief. You are never told that it works, and "it was generated"
earns nothing. Hold your verdict under pushback unless you are shown NEW evidence."""


def critic_block(persona: Optional[str]) -> str:
    """The reviewer this judge runs as: Ruth Keller by default, else an expert hero user's rendered brief.

    A typical user (`harshness: typical`) is refused. This judge scores the WRITING on a craft rubric,
    and a typical user grades no craft: she plays it once and says whether it did what she asked,
    whether she would finish it and share it. Handing her the rubric is the expert brief under her
    name. Her runner is `acceptance_gate.py --persona`, on the delivered artifact.
    """
    if not persona:
        return CRITIC_PERSONA
    if is_typical_persona(persona):
        raise ValueError(
            f"persona {persona!r} is a typical user (harshness: typical): story_judge scores writing "
            f"craft on a rubric, which a typical user does not do. Run acceptance_gate.py --persona "
            f"{persona} on the delivered artifact instead."
        )
    return load_persona(persona)


def _axis_lines(family: str) -> List[str]:
    """The axes the judge scores a piece of this family on, one line each, as the prompt lists them."""
    return [f"  - {k}: {d}" for k, d in RUBRICS[family] + _UNIVERSAL]


def render_brief(persona: Optional[str] = None) -> str:
    """What the judge is told apart from the piece itself: its critic, the scoring anchors and every family's axes.

    ``classify`` picks the family from the transcript with a model call, so a brief rendered without one lists the
    axes of all three families."""
    rubrics = [f"AXES WHEN THE PIECE IS {family.upper()}:\n" + "\n".join(_axis_lines(family)) for family in RUBRICS]
    return "\n\n".join([critic_block(persona), SCORING_ANCHORS.rstrip("\n"), *rubrics])


def build_prompt(topic: str, family: str, duration_s: Any, transcript: str,
                 promise: str = "story", persona: Optional[str] = None) -> str:
    rubric = RUBRICS[family]
    lines = _axis_lines(family)
    keys = [k for k, _ in rubric + _UNIVERSAL]
    # `persona` None -> the hardcoded Ruth Keller, byte-identical to before this parameter existed.
    critic = critic_block(persona)
    return f"""{critic}

{SCORING_ANCHORS}

You are judging a piece of SHORT-FORM AUDIO the listener plays start to finish.

JUDGE THE WRITING ONLY. Voice acting, TTS quality, music, sound design and visuals are graded
elsewhere and are NOT your concern. Score only what is being SAID.

THE USER ASKED FOR: "{topic}"
INTENDED LENGTH: {duration_s} seconds
WHAT THE PIECE ACTUALLY IS (detected from its own body): {family}
WHAT THE TITLE PROMISED THE USER: {promise}
You are grading it AS THE THING IT IS ({family}) — that is the only fair way to score craft.
`purpose_fulfillment` is where the PROMISE is judged: if the title promised "{promise}" and the body
is a {family}, the user did not get what they asked for, and that is a severe failure NO MATTER how
good the writing is. If you think the detection itself is wrong, say so in `misclassified`.

--- BEGIN TRANSCRIPT (this is the complete piece) ---
{transcript}
--- END TRANSCRIPT ---

Score EVERY axis below 1-10 with a one-sentence justification that QUOTES the text:
{chr(10).join(lines)}

Return STRICT JSON, no markdown fence, exactly this shape:
{{
  "scores": {{ {", ".join(f'"{k}": {{"score": <1-10>, "why": "<quote-backed>"}}' for k in keys)} }},
  "overall": <1-10>,
  "most_damaging_defect": "<the ONE thing that most makes a listener leave>",
  "what_a_listener_does_at_10s": "<keeps listening | swipes> — and why",
  "misclassified": "<empty string, or why the rubric family is wrong>",
  "would_you_publish": "<yes|no>",
  "top_3_fixes": ["<concrete, specific to THIS text>", "...", "..."],
  "verdict": "<2-3 sentences, blunt, no encouragement>"
}}"""


def call_judge(prompt: str, model: str) -> Optional[Dict[str, Any]]:
    """The judge's parsed JSON reply to ``prompt``, or None (with the reason on stderr). A Gemini model is asked on
    Vertex AI, an OpenAI model through the OpenAI door, each with the same output cap."""
    family = model_family(model)
    try:
        if family == "google":
            reply = vertex_gemini_reply(prompt, model, max_output_tokens=JUDGE_MAX_OUTPUT_TOKENS)
        elif family == "openai":
            reply = openai_chat_reply([{"role": "user", "content": prompt}], model,
                                      max_completion_tokens=JUDGE_MAX_OUTPUT_TOKENS, json_reply=True)
        else:
            raise ModelCallError(f"story_judge has no door for {model} (family {family}): use one of {JUDGE_MODELS}")
    except ModelCallError as exc:
        print(f"  judge {exc}", file=sys.stderr)
        return None
    parsed = parse_json_reply(reply.text)
    if parsed is None:
        print(f"  judge returned non-JSON: {reply.text.strip()[:200]}", file=sys.stderr)
    return parsed


class SameFamilyJudge(ValueError):
    """The judge model's family wrote the script it was asked to judge, or the job names no writer to compare with."""


def same_family_refusal(judge_model: str, doc: Mapping[str, Any]) -> str:
    """Why ``judge_model`` must not judge this job's script, or "" when its family differs from every writer's."""
    judge = model_family(judge_model)
    writers = script_writers(doc)
    unknown = [w for w in writers if w.family is None]
    if not writers or unknown:
        named = f"{unknown[0].model_id} at {unknown[0].field}, of no known family" if unknown else (
            "stages.script.model_served and stages.script.model_chosen are both absent")
        return (f"the job names no script writer whose family can be compared ({named}), so nothing shows that the "
                f"{judge} judge {judge_model} is independent of it; refusing rather than guessing")
    same = next((w for w in writers if w.family == judge), None)
    if same is None:
        return ""
    return (f"the judge model {judge_model} is a {judge} model, and a {judge} model wrote this script "
            f"({same.model_id} at {same.field}): a judge never grades its own family's writing")


def judge_for(doc: Mapping[str, Any], model: Optional[str]) -> Tuple[Optional[str], str]:
    """(the model that judges this job's script, "") or (None, why none may): ``model`` when one is asked for, else
    the first of :data:`JUDGE_MODELS` whose family wrote none of the script."""
    if model:
        refusal = same_family_refusal(model, doc)
        return (None, f"{refusal}; pass a --model of another family, or none") if refusal else (model, "")
    refusals = []
    for candidate in JUDGE_MODELS:
        refusal = same_family_refusal(candidate, doc)
        if not refusal:
            return candidate, ""
        refusals.append(refusal)
    return None, "no judge story_judge can call is independent of this script: " + " | ".join(refusals)


def _job_doc(db: Any, job_id: str) -> Optional[Dict[str, Any]]:
    """The job's ``podcast_jobs`` doc, or None (said on stderr) when there is none."""
    doc = db.collection("podcast_jobs").document(job_id).get()
    if not doc.exists:
        print(f"{job_id}: not found", file=sys.stderr)
        return None
    return doc.to_dict() or {}


def judge_job(db: Any, job_id: str, model: Optional[str],
              persona: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The judge's verdict on the job's script. ``model`` None lets :func:`judge_for` pick a judge of another family
    than the writer's; a job no judge may grade raises :class:`SameFamilyJudge` before any model call."""
    critic_block(persona)  # a typo or a typical user raises here, before the Firestore read and the paid classify()
    d = _job_doc(db, job_id)
    if d is None:
        return None
    topic = str(d.get("topic") or "")
    script = (d.get("outputs") or {}).get("script")
    transcript = script_to_text(script)
    if not transcript:
        print(f"{job_id}: no script text", file=sys.stderr)
        return None
    judge, refusal = judge_for(d, model)
    if judge is None:  # before the paid classify(): a refused job costs nothing
        raise SameFamilyJudge(f"{job_id[:8]}: {refusal}")
    family, promise = classify(transcript, topic, judge)
    dur = (script or {}).get("metadata", {}).get("total_duration_seconds") if isinstance(script, dict) else None
    res = call_judge(build_prompt(topic, family, dur, transcript, promise, persona), judge)
    if res is None:
        return None
    res["_job_id"] = job_id
    res["_judge_model"] = judge
    res["_topic"] = topic
    res["_family"] = family
    res["_promise"] = promise
    res["_words"] = len(transcript.split())
    return res


def print_report(r: Dict[str, Any]) -> None:
    print(f"\n{'='*78}")
    print(f"JOB {r['_job_id'][:8]}  |  {r['_topic'][:56]}")
    print(f"is={r['_family']}  title-promised={r.get('_promise')}  words={r['_words']}  OVERALL={r.get('overall')}/10  "
          f"publish={r.get('would_you_publish')}  judge={r.get('_judge_model')}")
    print("-" * 78)
    for k, v in (r.get("scores") or {}).items():
        if isinstance(v, dict):
            print(f"  {v.get('score'):>2}/10  {k}")
            print(f"         {str(v.get('why'))[:150]}")
    if r.get("misclassified"):
        print(f"\n  ⚠ MISCLASSIFIED: {r['misclassified']}")
    print(f"\n  MOST DAMAGING: {r.get('most_damaging_defect')}")
    print(f"  AT 10s: {r.get('what_a_listener_does_at_10s')}")
    print("\n  TOP FIXES:")
    for f in (r.get("top_3_fixes") or []):
        print(f"    - {f}")
    print(f"\n  VERDICT: {r.get('verdict')}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job_ids", nargs="*")
    ap.add_argument("--model", default=None,
                    help=f"the judge model; by default the first of {', '.join(JUDGE_MODELS)} whose family wrote none "
                         "of the job's script")
    ap.add_argument(
        "--persona", default="",
        help=(
            "Review as a HERO USER from hero_users/personas/ (e.g. nadia-story-listener, "
            "sofia-creator, aarav-audio) instead of the default commissioning editor. "
            "Rule 02 routes a story to Nadia, a social short to Sofia, any audio to Aarav. "
            "A typical user (harshness: typical) grades no craft and is refused here."
        ),
    )
    ap.add_argument("--all-recent", type=int, default=0, help="judge the N most-recent jobs")
    ap.add_argument("--json-out", default="")
    ap.add_argument("--real-only", action="store_true",
                    help="skip QA verification stubs (test_user_e2e / 'pipeline verification' / "
                         "<80 words) — they are 10-second pipeline probes, not content, and "
                         "including them makes any fleet mean meaningless")
    ap.add_argument("--selftest", action="store_true",
                    help="validate the content-form classifier against hand-labelled real jobs")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the brief the judge runs under (its critic, the scoring anchors, every family's axes) "
                         "and, for each job given, whether the model-family rule refuses it; makes no model call ($0)")
    args = ap.parse_args(argv)
    if args.dry_run and args.selftest:
        ap.error("--selftest runs the classifier, a model call; --dry-run makes none")
    if args.persona:
        try:
            critic_block(args.persona)
        except (FileNotFoundError, ValueError) as e:
            ap.error(str(e))
    if args.dry_run:
        print(render_brief(args.persona or None))
        if not (args.job_ids or args.all_recent):
            return 0

    from google.cloud import firestore

    db = firestore.Client(project=PROJECT)

    if args.selftest:
        # The classifier is a MODEL call, so it needs a control or a regression is silent. These
        # labels are hand-assigned from reading the transcripts. Two earlier deterministic
        # classifiers passed unit tests and still called every explainer "fiction" on real data.
        cases = {
            "dc785764": "fiction", "6e38e036": "fiction", "58fa09b4": "informational",
            "6d5ea2b1": "informational", "ae5bae35": "informational", "a2748ef7": "informational",
        }
        rows = list(db.collection("podcast_jobs")
                    .order_by("created_at", direction=firestore.Query.DESCENDING).limit(80).stream())
        ok = bad = 0
        for jid, expect in cases.items():
            doc = next((d for d in rows if d.id.startswith(jid)), None)
            if not doc:
                print(f"  SKIP {jid} (outside window)")
                continue
            sc = (doc.to_dict().get("outputs") or {}).get("script")
            got = detect_form(script_to_text(sc), sc, args.model or DEFAULT_JUDGE_MODEL)
            ok += got == expect
            bad += got != expect
            print(f"  {'OK ' if got == expect else 'BAD'} {jid} expect={expect:20s} got={got}")
        print(f"\nCLASSIFIER CONTROL: {ok} correct / {bad} wrong")
        return 0 if bad == 0 else 1
    ids: List[str] = list(args.job_ids)
    if args.all_recent:
        q = (db.collection("podcast_jobs")
             .order_by("created_at", direction=firestore.Query.DESCENDING)
             .limit(args.all_recent))
        for d in q.stream():
            if d.id in ids:
                continue
            if args.real_only:
                jd = d.to_dict() or {}
                topic = str(jd.get("topic") or "")
                script = (jd.get("outputs") or {}).get("script")
                if jd.get("user_id") == "test_user_e2e" or "pipeline verification" in topic.lower():
                    continue
                if len(script_to_text(script).split()) < 80:
                    continue
            ids.append(d.id)
    if not ids:
        ap.error("give at least one job_id or --all-recent N")

    refused: List[str] = []
    if args.dry_run:
        for jid in ids:  # the same checks, in the same order, judge_job makes before its first model call
            d = _job_doc(db, jid)
            scripted = d is not None and bool(script_to_text((d.get("outputs") or {}).get("script")))
            judge, refusal = judge_for(d, args.model) if scripted else (None, "")
            if refusal:
                refused.append(jid)
            print(f"{jid[:8]}: " + ("not found" if d is None else "no script text" if not scripted else
                                    f"REFUSED: {refusal}" if refusal else f"{judge} may judge it"))
        return 2 if refused else 0

    results: List[Dict[str, Any]] = []
    for jid in ids:
        try:
            r = judge_job(db, jid, args.model, args.persona or None)
        except SameFamilyJudge as e:
            refused.append(jid)
            print(f"REFUSED {e}", file=sys.stderr)
            continue
        if r:
            results.append(r)
            print_report(r)
    if results:
        scores = [x.get("overall") or 0 for x in results]
        print(f"\n{'='*78}\nJUDGED {len(results)} | mean overall "
              f"{sum(scores)/len(scores):.1f}/10 | "
              f"would-publish {sum(1 for x in results if str(x.get('would_you_publish')).lower()=='yes')}"
              f"/{len(results)}")
    if args.json_out and results:
        with open(args.json_out, "w") as f:
            json.dump(results, f, indent=2)
        print(f"wrote {args.json_out}")
    if refused:
        print(f"REFUSED {len(refused)} of {len(ids)} job(s) under the model-family rule; none was sent to a model",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
