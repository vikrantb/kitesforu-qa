"""Loads the eval set's rows from ``eval_set/rows.yaml``, refusing a row the create API or the judges could not use.

A preference key the door's request model does not declare is refused here because that model drops it without an
error: a typo would freeze, and later create, a different job from the one the row describes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ROWS_FILE = REPO_ROOT / "eval_set" / "rows.yaml"

GROUPS = ("shorts", "long-two-host", "long-solo", "fiction", "other-speakers", "lessons", "writeups", "language")

# The declared fields of each door's create request, mirrored from the request models (this repo does not import
# them): kitesforu-schemas models.py CreateJobRequest, CreateCourseRequest, CreateClassRequest, CreateWriteupRequest,
# and kitesforu-api routes/interview_prep/crud.py CreateInterviewPrepRequest. `topic` is the row's own field.
# `short_video` is the podcasts door's query parameter (?short_video=true), not a body field.
DOOR_FIELDS: dict[str, frozenset[str]] = {
    "podcasts": frozenset({
        "duration_min", "style", "audience", "language", "notify_email", "send_notification", "allow_premium",
        "quality_tier", "source_writeup_id", "tier", "skip_clarifier", "topic_is_generated", "intro_enabled",
        "wants_visuals", "visuals_opt_out", "custom_instructions", "economy_mode", "full_control", "format",
        "speakers", "content_rating", "episode_type", "listener_context", "listener_intent", "content_type",
        "audio_drama_config", "short_video", "end_cta",
    }),
    "courses": frozenset({
        "title", "description", "total_episodes", "episode_duration_min", "style", "tone", "target_audience",
        "difficulty_level", "language", "voice_quality", "priority", "economy_mode", "quality_tier", "skip_clarifier",
    }),
    "classes": frozenset({
        "subject", "grade_level", "total_lessons", "lesson_duration_min", "quiz_enabled", "questions_per_lesson",
        "mastery_threshold", "generation_mode", "style", "language", "target_audience", "voice_quality", "priority",
        "audience_type", "content_voice", "options_per_question", "bloom_distribution", "discipline", "course_level",
        "learning_outcomes", "category", "industry", "business_objective",
    }),
    "interview-prep": frozenset({
        "candidate_text", "candidate_url", "candidate_profile", "target_text", "target_url", "company_name",
        "target_role", "target_profile", "help_context", "prep_overview", "technical_skills", "functional_skills",
        "total_episodes", "episode_duration_min", "style", "language", "creation_mode", "resume_text",
        "job_description_text", "job_url", "gaps", "strengths", "draft_episodes", "gap_summary",
        "gap_recommended_episode_count", "episode_type",
    }),
    "writeups": frozenset({"formats_requested", "source_type", "source_podcast_id", "settings"}),
}

# The preference that carries each door's length, in minutes. A writeup's length is in words.
DURATION_FIELD = {
    "podcasts": "duration_min",
    "courses": "episode_duration_min",
    "classes": "lesson_duration_min",
    "interview-prep": "episode_duration_min",
}
SERIES_DOORS = frozenset({"courses", "classes", "interview-prep"})

_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_REQUIRED = ("id", "group", "format", "length", "topic", "who_it_is_for", "door", "preferences", "judges", "source_job")
_OPTIONAL = ("episode", "notes")


class RowError(ValueError):
    """A row the harness cannot use."""


@dataclass(frozen=True)
class Length:
    """A row's length: seconds or minutes for audio, words for a writeup. Exactly one is set."""

    seconds: float | None = None
    words: int | None = None

    @property
    def minutes(self) -> float | None:
        return None if self.seconds is None else self.seconds / 60.0

    def describe(self) -> str:
        if self.words is not None:
            return f"about {self.words} words"
        assert self.seconds is not None
        if self.seconds < 120:
            return f"{self.seconds:g} seconds"
        return f"{self.seconds / 60:g} minutes"


@dataclass(frozen=True)
class EvalRow:
    id: str
    group: str
    format: str
    length: Length
    topic: str
    who_it_is_for: str
    door: str
    preferences: dict[str, Any]
    typical_judges: tuple[str, ...]
    expert_judges: tuple[str, ...]
    source_job: str
    episode: int | None = None
    notes: str = ""

    @property
    def is_short_video(self) -> bool:
        return bool(self.preferences.get("short_video"))


def _length(row_id: str, raw: Any) -> Length:
    if not isinstance(raw, dict) or len(raw) != 1:
        raise RowError(f"{row_id}: length must be one of {{seconds: N}}, {{minutes: N}}, {{words: N}}; got {raw!r}")
    (unit, value), = raw.items()
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise RowError(f"{row_id}: length {unit} must be a positive number; got {value!r}")
    if unit == "seconds":
        return Length(seconds=float(value))
    if unit == "minutes":
        return Length(seconds=float(value) * 60.0)
    if unit == "words":
        return Length(words=int(value))
    raise RowError(f"{row_id}: length unit must be seconds, minutes or words; got {unit!r}")


def _names(row_id: str, raw: Any, which: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(n, str) and n for n in raw):
        raise RowError(f"{row_id}: judges.{which} must be a list of persona names; got {raw!r}")
    return tuple(raw)


def parse_row(raw: Any) -> EvalRow:
    if not isinstance(raw, dict):
        raise RowError(f"a row must be a mapping; got {raw!r}")
    row_id = str(raw.get("id", "<no id>"))
    missing = [k for k in _REQUIRED if k not in raw]
    unknown = sorted(set(raw) - set(_REQUIRED) - set(_OPTIONAL))
    if missing or unknown:
        raise RowError(f"{row_id}: missing fields {missing}, unknown fields {unknown}")
    if not _ID.match(row_id):
        raise RowError(f"{row_id}: id must be a lowercase slug")
    if raw["group"] not in GROUPS:
        raise RowError(f"{row_id}: group {raw['group']!r} is not one of {GROUPS}")
    door = raw["door"]
    if door not in DOOR_FIELDS:
        raise RowError(f"{row_id}: door {door!r} is not one of {sorted(DOOR_FIELDS)}")
    prefs = raw["preferences"]
    if not isinstance(prefs, dict):
        raise RowError(f"{row_id}: preferences must be a mapping")
    undeclared = sorted(set(prefs) - DOOR_FIELDS[door])
    if undeclared:
        raise RowError(f"{row_id}: preferences {undeclared} are not fields of the {door} create request")
    for text_field in ("format", "topic", "who_it_is_for"):
        if not isinstance(raw[text_field], str) or not raw[text_field].strip():
            raise RowError(f"{row_id}: {text_field} must be non-empty text")
    if not isinstance(raw["source_job"], str):
        raise RowError(f"{row_id}: source_job must be text (empty until the row is frozen)")
    length = _length(row_id, raw["length"])
    duration_field = DURATION_FIELD.get(door)
    if duration_field is None:
        if length.words is None:
            raise RowError(f"{row_id}: a {door} row's length is in words")
    else:
        if length.minutes is None:
            raise RowError(f"{row_id}: a {door} row's length is in seconds or minutes")
        asked = prefs.get(duration_field)
        if not isinstance(asked, (int, float)) or abs(float(asked) - length.minutes) > 1e-6:
            raise RowError(f"{row_id}: length is {length.minutes:g} min but {duration_field} is {asked!r}")
    episode = raw.get("episode")
    if door in SERIES_DOORS:
        if not isinstance(episode, int) or isinstance(episode, bool) or episode < 1:
            raise RowError(f"{row_id}: a {door} row names the episode it judges (episode: N)")
    elif episode is not None:
        raise RowError(f"{row_id}: only a course, class or interview-prep row has an episode")
    judges = raw["judges"]
    if not isinstance(judges, dict) or set(judges) != {"typical", "experts"}:
        raise RowError(f"{row_id}: judges must be {{typical: [...], experts: [...]}}")
    typical = _names(row_id, judges["typical"], "typical")
    if not typical:
        raise RowError(f"{row_id}: a row needs at least one typical judge, who gives the verdict")
    return EvalRow(
        id=row_id,
        group=raw["group"],
        format=raw["format"],
        length=length,
        topic=raw["topic"],
        who_it_is_for=raw["who_it_is_for"],
        door=door,
        preferences=dict(prefs),
        typical_judges=typical,
        expert_judges=_names(row_id, judges["experts"], "experts"),
        source_job=raw["source_job"],
        episode=episode,
        notes=str(raw.get("notes") or ""),
    )


def load_rows(path: Path = DEFAULT_ROWS_FILE) -> list[EvalRow]:
    """Every row in ``path``, in file order. Raises :class:`RowError` on the first row the harness cannot use."""
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise RowError(f"{path}: not a readable YAML file ({exc})") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("version"), int) or not isinstance(doc.get("rows"), list):
        raise RowError(f"{path}: expected {{version: N, rows: [...]}}")
    rows = [parse_row(raw) for raw in doc["rows"]]
    seen: set[str] = set()
    for row in rows:
        if row.id in seen:
            raise RowError(f"{row.id}: duplicate row id")
        seen.add(row.id)
    return rows


def select_rows(rows: list[EvalRow], ids: list[str] | None) -> list[EvalRow]:
    """The rows named by ``ids`` in file order, or every row when ``ids`` is empty. An unknown id is refused."""
    if not ids:
        return list(rows)
    known = {r.id for r in rows}
    unknown = sorted(set(ids) - known)
    if unknown:
        raise RowError(f"unknown row ids: {unknown}")
    wanted = set(ids)
    return [r for r in rows if r.id in wanted]
