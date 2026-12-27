"""A hero-user persona can be RUN, and a story has a reviewer at all.

TWO GAPS, found by auditing before building (the audit is the reason this is ~60 lines instead of
a second judge):

1. **No persona covered story/emotional content.** The six existing personas are audio quality,
   L&D, technical correctness, study, job-seeking and short-form craft — every one of them reviews
   INFORMATIONAL content. `.claude/rules/02-done.md` routes social-short -> Sofia, audio -> Aarav,
   course -> Elena, and had NO row for a romance or drama. That is exactly the content class the
   founder complained about.

2. **Nothing could RUN a persona.** `hero_users/` contains no executable at all; the personas were
   data for a human to paste. `story_judge.py` had the whole harness — model call, JSON contract,
   rubric, anti-sycophancy anchors, report — behind ONE hardcoded critic (Ruth Keller).

So this extends `story_judge.py` rather than adding a second judge (rule #19). `--persona` swaps
the critic block; everything else is unchanged, and omitting it is byte-identical to before.

WHAT IS DELIBERATELY NOT CLAIMED: `story_judge` scores the WRITING — its own prompt says voice,
music and visuals are graded elsewhere. So this does not yet answer the founder's visual complaint
("what are the slides based animations doing here"); it answers the narrative half. The remaining
half needs a runner over the DELIVERED video, and that is filed rather than pretended.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import story_judge  # noqa: E402

_PERSONA_DIR = Path(__file__).resolve().parent.parent / "hero_users" / "personas"


def _prompt(persona=None):
    return story_judge.build_prompt("a love story", "fiction", 600, "a transcript", "story", persona)


class TestTheStoryPersonaExists:
    def test_a_story_persona_is_present(self):
        assert (_PERSONA_DIR / "nadia-story-listener.yaml").exists(), (
            "no persona covers fiction/drama — the content class the founder complained about"
        )

    def test_her_brief_rejects_an_explainer_line_spoken_inside_a_story(self):
        """Her calibration case (hero_users/calibration/README.md) is writing advice phrased as a statistic, spoken
        as a story's last line: the rendered brief must carry the trigger that rejects it."""
        assert "to put a concrete number on it" in story_judge.load_persona("nadia-story-listener").lower()


class TestThePersonaIsLIVE:
    """A flag that does not reach the prompt is the defect this repo keeps shipping."""

    def test_omitting_the_flag_is_byte_identical(self):
        assert _prompt() == _prompt(None)
        assert "RUTH KELLER" in _prompt()

    def test_the_flag_actually_swaps_the_critic(self):
        n = _prompt("nadia-story-listener")
        assert "Nadia" in n
        assert "RUTH KELLER" not in n, "the persona was appended, not substituted"
        assert n != _prompt(), "the prompt did not change — the flag is inert"

    def test_the_personas_own_verdict_question_reaches_the_prompt(self):
        """Not just her name — the question she is actually answering."""
        assert "1am" in _prompt("nadia-story-listener")

    @pytest.mark.parametrize("name", ["sofia-creator", "aarav-audio", "maya-student"])
    def test_every_other_persona_loads_too(self, name: str):
        """This is a shared runner, not a Nadia-shaped hole."""
        out = story_judge.load_persona(name)
        assert len(out) > 200 and "You see ONLY the artifact" in out


def test_a_typo_RAISES_instead_of_silently_using_the_default():
    """The failure mode that makes a review worthless without announcing itself.

    A silent fallback to Ruth Keller would make `--persona nadia-storey-listener` look like it
    worked and produce a confident report from the wrong reviewer.
    """
    with pytest.raises(FileNotFoundError) as e:
        story_judge.load_persona("no-such-persona")
    assert "available:" in str(e.value), "the error must name the valid personas"


class TestTheGateCanRunAPersonaOnTheDELIVEREDVIDEO:
    """The other half of the founder's ask — the one `story_judge` structurally cannot answer.

    `story_judge` scores the WRITING; its own prompt says voice, music and visuals are graded
    elsewhere. So it cannot answer "what are the slides based animations doing here". The frames
    live in `acceptance_gate.py`, which extracts them at fps=1/3 across the FULL duration and emits
    a manifest — but its ADVERSARY instruction was generic, with no way to say which hero user is
    reviewing. The persona system and the frame system could not meet.

    `--persona` joins them, reusing `story_judge.load_persona` so there is ONE owner of what a
    persona brief looks like.
    """

    def _brief(self, persona=None):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import acceptance_gate

        return acceptance_gate._adversary_brief(persona)

    def test_omitting_the_persona_is_byte_identical(self):
        b = self._brief()
        assert b.startswith("Run the ADVERSARY:")
        assert "Nadia" not in b

    def test_a_persona_brief_carries_the_reviewer_AND_the_frame_instruction(self):
        b = self._brief("nadia-story-listener")
        assert "Nadia" in b, "the persona did not reach the brief"
        assert "1am" in b, "her own verdict question is missing"
        # The half that makes it about the DELIVERED VIDEO rather than a script.
        assert "EVERY frame" in b and "never" in b and "one hero frame" in b, (
            "the brief does not tell the reviewer to judge the whole duration"
        )
        assert b.endswith(self._brief()), "the generic adversary brief was dropped, not extended"

    def test_a_typo_RAISES_here_too(self):
        """Same contract as story_judge: a silent fallback would produce a confident verdict from
        the wrong reviewer, on frames."""
        with pytest.raises(FileNotFoundError):
            self._brief("nadia-storey-listener")

# ══════════════════════════════════════════════════════════════════════════════════════════════
# THE HOLE THE #172 CODE-CRITIC FOLLOW-UP FOUND.
#
# `test_every_other_persona_loads_too` asserted `len(out) > 200` and that an anchor sentence is
# present. BOTH are satisfied by the static f-string scaffolding in `load_persona` itself — neither
# reads a byte of the YAML. Verified by gutting `sofia-creator.yaml` to a single `name:` line:
# len=400, anchor present, 12 tests green. Renaming any key the template reads (`register` ->
# `voice_register`, the realistic drift) is equally invisible.
#
# That matters more than a normal test gap. The persona file IS the anti-rubber-stamp mechanism
# (rule 02: "a review that agrees to be agreeable is a failed review"). A hollow persona does not
# fail loudly — it yields a generic, uncalibrated critic that still returns a confident verdict.
# `load_persona`'s own docstring says it exists to stop exactly this one level up: "a silent
# fallback to Ruth Keller would make a `--persona` typo look like it worked". The typo path raises
# correctly. The empty-or-renamed-key path did not.
#
# Compounding it, the old parametrize list was hardcoded to three of the seven personas, so
# elena-ld, marcus-technical and priya-jobseeker were never loaded by any test — and a persona
# added later would not be either. The list below GLOBS the directory so new personas are covered
# the day they land.
# ══════════════════════════════════════════════════════════════════════════════════════════════

#: Every scalar field `story_judge.load_persona` interpolates, as the renderer declares them. Each must reach the
#: rendered brief, or that section of the critic's character is silently blank. `rejection_triggers`, a list, has
#: its own test below.
_RENDERED_KEYS = tuple(k for k in story_judge._RENDERED_KEYS if k != "rejection_triggers")

_ALL_PERSONAS = sorted(p.stem for p in _PERSONA_DIR.glob("*.yaml"))


def test_the_renderer_declares_the_list_field_it_renders() -> None:
    """The scalar test below drops `rejection_triggers` by name: a rename on either side must not drop it silently."""
    assert "rejection_triggers" in story_judge._RENDERED_KEYS
    assert set(_RENDERED_KEYS) | {"rejection_triggers"} == set(story_judge._RENDERED_KEYS)


def test_the_persona_directory_is_not_empty() -> None:
    """POSITIVE CONTROL for the glob below: an empty directory would make every globbed test vacuously
    pass by collecting zero cases, which is the same class of hole this section exists to close."""
    assert len(_ALL_PERSONAS) >= 7, f"expected the 7 known personas, globbed {_ALL_PERSONAS}"


@pytest.mark.parametrize("name", _ALL_PERSONAS)
def test_every_persona_renders_its_own_content_not_just_scaffolding(name: str) -> None:
    """The persona's OWN words must reach the brief. Fails if a key is renamed, emptied or dropped —
    the drift the two length/anchor assertions could not see."""
    import yaml

    raw = yaml.safe_load((_PERSONA_DIR / f"{name}.yaml").read_text()) or {}
    out = story_judge.load_persona(name)
    missing = []
    for key in _RENDERED_KEYS:
        val = str(raw.get(key) or "").strip()
        assert val, f"{name}.yaml has no non-empty {key!r} — the brief renders that section blank"
        # First line is enough: several fields are multi-line prose the template re-wraps.
        probe = val.splitlines()[0].strip()
        if probe and probe not in out:
            missing.append(key)
    assert not missing, (
        f"{name}: {missing} present in the YAML but absent from the rendered brief — "
        f"load_persona is dropping them (renamed key, or template drift)"
    )


@pytest.mark.parametrize("name", _ALL_PERSONAS)
def test_every_persona_renders_its_rejection_triggers(name: str) -> None:
    """`rejection_triggers` is the list that makes the critic REFUSE. It renders through a separate
    join, so it drifts independently of the scalar fields above."""
    import yaml

    raw = yaml.safe_load((_PERSONA_DIR / f"{name}.yaml").read_text()) or {}
    triggers = [str(t).strip() for t in (raw.get("rejection_triggers") or []) if str(t).strip()]
    assert triggers, f"{name}.yaml has no rejection_triggers — the critic refuses nothing"
    out = story_judge.load_persona(name)
    absent = [t for t in triggers if t.splitlines()[0].strip() not in out]
    assert not absent, f"{name}: rejection triggers missing from the rendered brief: {absent}"



# ══════════════════════════════════════════════════════════════════════════════════════════════
# THE OTHER DIRECTION: a key ADDED to a persona file is visible.
#
# The tests above prove every key the renderer reads reaches the brief. A key it does NOT read was
# invisible: `person`, `cold`, `pushback_resistance`, `model_family_must_differ_from_generator` and
# `known_bad_fixture` sat in every persona file and no code read them. The brief's closing lines
# hold the cold and pushback behaviour for every persona, story_judge enforces the family rule for
# every reviewer, and the known-bad cases live in hero_users/calibration/README.md. So every key is
# now rendered, read by named code, or kept on purpose with its reason, as story_judge declares.
# ══════════════════════════════════════════════════════════════════════════════════════════════


def _undeclared_keys(spec: dict) -> list:
    declared = (set(story_judge._RENDERED_KEYS) | set(story_judge._READ_BY)
                | set(story_judge._DELIBERATELY_UNRENDERED))
    return sorted(set(spec) - declared)


@pytest.mark.parametrize("name", _ALL_PERSONAS)
def test_every_persona_key_is_rendered_read_or_deliberately_unrendered(name: str) -> None:
    import yaml

    stray = _undeclared_keys(yaml.safe_load((_PERSONA_DIR / f"{name}.yaml").read_text()) or {})
    assert not stray, (
        f"{name}.yaml declares {stray}, which nothing renders or reads: render it in load_persona, read it in "
        f"named code (story_judge._READ_BY, with a pin below), or list it in story_judge._DELIBERATELY_UNRENDERED "
        f"with why"
    )


def test_a_key_added_to_a_persona_reds_the_check() -> None:
    """POSITIVE CONTROL for the test above: it must see a key no code reads, the drift it exists for."""
    import yaml

    raw = yaml.safe_load((_PERSONA_DIR / "nadia-story-listener.yaml").read_text())
    assert _undeclared_keys(raw) == []
    assert _undeclared_keys({**raw, "cold": True}) == ["cold"]


def test_the_three_kinds_of_key_are_disjoint_and_each_names_its_reader_or_reason() -> None:
    rendered, read = set(story_judge._RENDERED_KEYS), set(story_judge._READ_BY)
    kept = story_judge._DELIBERATELY_UNRENDERED
    assert not (rendered & read) and not (rendered & set(kept)) and not (read & set(kept))
    assert all(str(reader).strip() for reader in story_judge._READ_BY.values())
    assert all(str(why).strip() for why in kept.values())


@pytest.mark.parametrize("name", _ALL_PERSONAS)
def test_every_brief_holds_the_cold_and_pushback_behaviour_in_the_second_person(name: str) -> None:
    """What `cold`, `pushback_resistance` and `person` declared and nothing read, pinned where it lives: the brief."""
    import yaml

    raw = yaml.safe_load((_PERSONA_DIR / f"{name}.yaml").read_text())
    out = story_judge.load_persona(name)
    assert out.startswith(f"You are {raw['name']}, a real person"), "the brief no longer addresses the reviewer"
    assert "You see ONLY the artifact and the brief. You are never told that it works" in out, "the cold line is gone"
    assert "Hold your verdict under pushback unless you are shown NEW evidence." in out, "the pushback line is gone"


_SYNTHETIC_PERSONA = {
    "name": "Zed", "archetype": "a synthetic probe reviewer", "surface": "probe-surface-a", "harshness": "high",
    "background": "A synthetic background.", "goal": "A synthetic goal.", "home_domain": "A synthetic domain.",
    "error_class": "A synthetic error class.", "quality_bar": "A synthetic bar.",
    "rejection_triggers": ["A synthetic trigger."], "verdict_question": "A synthetic question?",
    "register": "A synthetic register.",
}


def _probe_persona(tmp_path, monkeypatch, **changes) -> str:
    """A synthetic persona in its own directory, loaded through the one loader every reader here uses."""
    import yaml

    (tmp_path / "zz-probe.yaml").write_text(yaml.safe_dump({**_SYNTHETIC_PERSONA, **changes}))
    monkeypatch.setattr(story_judge, "PERSONA_DIR", tmp_path)
    return "zz-probe"


def _harshness_decides_the_kind(tmp_path, monkeypatch) -> None:
    assert story_judge.is_typical_persona(_probe_persona(tmp_path, monkeypatch, harshness="typical")) is True
    assert story_judge.is_typical_persona(_probe_persona(tmp_path, monkeypatch, harshness="high")) is False


def _surface_reaches_the_gates_brief(tmp_path, monkeypatch) -> None:
    import acceptance_gate

    first = acceptance_gate._adversary_brief(_probe_persona(tmp_path, monkeypatch, surface="probe-surface-a"))
    assert "THE SURFACE YOU WERE WRITTEN FOR: probe-surface-a." in first
    second = acceptance_gate._adversary_brief(_probe_persona(tmp_path, monkeypatch, surface="probe-surface-b"))
    assert "probe-surface-b" in second and "probe-surface-a" not in second


#: One behaviour pin per key `story_judge._READ_BY` declares read: the declaration cannot outlive its reader.
_READ_PINS = {"harshness": _harshness_decides_the_kind, "surface": _surface_reaches_the_gates_brief}


def test_every_key_declared_read_has_a_pin() -> None:
    assert set(_READ_PINS) == set(story_judge._READ_BY)


@pytest.mark.parametrize("key", sorted(_READ_PINS))
def test_a_key_declared_read_is_read_by_its_named_code(key: str, tmp_path, monkeypatch) -> None:
    _READ_PINS[key](tmp_path, monkeypatch)


def test_a_malformed_persona_file_fails_by_naming_itself(tmp_path, monkeypatch) -> None:
    """#172 code-critic finding 8. A persona that parses to a list or a bare scalar used to escape
    `load_persona`'s careful contract with `AttributeError: 'list' object has no attribute 'get'` —
    which never names the file, making a malformed persona HARDER to diagnose than a typo'd name.
    Same failure mode as the FileNotFoundError beside it, so it gets the same treatment."""
    import yaml  # noqa: F401 — the loader imports it lazily; fail early here if it is absent

    for body, kind in (("- a\n- b\n", "list"), ("just a string\n", "str")):
        probe = _PERSONA_DIR / "zz-malformed-probe.yaml"
        probe.write_text(body)
        try:
            with pytest.raises(ValueError, match=r"parsed to \w+, not a mapping"):
                story_judge.load_persona("zz-malformed-probe")
        finally:
            probe.unlink(missing_ok=True)
        assert not probe.exists(), f"{kind} probe left behind"


def test_the_typo_path_still_raises_and_still_lists_what_exists() -> None:
    """CONTROL for the test above: widening the error handling must not swallow the typo contract
    `load_persona`'s docstring depends on — a silent fallback would make a `--persona` typo look
    like it worked."""
    with pytest.raises(FileNotFoundError) as e:
        story_judge.load_persona("nope-not-a-persona")
    assert "nadia-story-listener" in str(e.value), "the error no longer lists available personas"


# ══════════════════════════════════════════════════════════════════════════════════════════════
# ROUTING — #172 design lens F2. Nadia shipped in #171 and NOTHING routed to her: the workflow's
# ROUTES table had no `episode` key, so a story surface fell through to the sofia/marcus default,
# while two new `--persona` help strings asserted "Rule 02 routes story->Nadia". Four routing
# tables said six heroes and a fifth (the CLI help) disagreed with all of them.
#
# A persona nothing routes to is "selected is not used" in its purest form. This makes the next one
# impossible to ship unrouted, in the only table that lives in this repo.
# ══════════════════════════════════════════════════════════════════════════════════════════════

_README = _PERSONA_DIR.parent / "README.md"


@pytest.mark.parametrize("name", _ALL_PERSONAS)
def test_every_persona_declares_a_surface(name: str) -> None:
    """`surface` is what routing keys on, and `load_persona` drops it — so nothing else notices."""
    import yaml

    raw = yaml.safe_load((_PERSONA_DIR / f"{name}.yaml").read_text()) or {}
    assert str(raw.get("surface") or "").strip(), (
        f"{name}.yaml declares no `surface` — it cannot be routed to, and the brief cannot warn "
        f"a reviewer that it is being pointed at the wrong artifact"
    )


@pytest.mark.parametrize("name", _ALL_PERSONAS)
def test_every_persona_appears_in_the_routing_table(name: str) -> None:
    """The README routing map is the in-repo table. A persona absent from it is unreachable by the
    routed path however good the YAML is."""
    body = _README.read_text()
    display = name.split("-")[0].capitalize()
    assert display in body, (
        f"{name} is not named anywhere in hero_users/README.md — add a routing row, or it ships "
        f"as a persona nothing routes to (see #171/#172)"
    )
