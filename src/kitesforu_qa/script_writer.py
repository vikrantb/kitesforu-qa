"""The model families that wrote a job's shipped script, as the producer records them on the job doc.

The producer stamps the writer under ``stages.script`` (kitesforu-workers ``stages/audio/shipped_take.py`` and
``stages/script/model_choice_telemetry.py``):

* ``model_served`` / ``model_served_provider``: the model whose take SHIPPED, the first take or the quality gate's
  rewrite. A provider failover can make it a different family from the one the router selected.
* ``expansion_model_served`` / ``expansion_model_served_provider``: the post-gate expansion's writer when its turns
  shipped, else None. An expanded script carries both writers' text, so both are its writers.
* ``model_chosen`` / ``model_provider``: the writer the router SELECTED. Read only when ``model_served`` is absent or
  None (a job from before the producer stamped it, or a checkpoint resume's first take): a failover can serve another.

A job that records none of them names no writer, and :func:`script_writers` returns no writer for it rather than a
guess: a caller that needs the family must treat "unknown" as unknown.
"""
from __future__ import annotations

from typing import Any, Mapping, NamedTuple

#: The model families, in the vocabulary the prompt-eval judge families use (``prompt_eval.packets.FAMILIES``).
FAMILIES = ("anthropic", "google", "openai")

#: A model id's prefix names its family whichever provider served it.
_FAMILY_BY_MODEL_PREFIX = (
    ("claude", "anthropic"), ("anthropic", "anthropic"),
    ("gemini", "google"), ("gemma", "google"),
    ("gpt", "openai"), ("chatgpt", "openai"), ("o1", "openai"), ("o3", "openai"), ("o4", "openai"),
)


def model_family(model_id: str | None, provider: str | None = None) -> str | None:
    """The family a model belongs to: from its id's prefix, else the provider that served it; None when neither says."""
    model = str(model_id or "").strip().lower()
    for prefix, family in _FAMILY_BY_MODEL_PREFIX:
        if model.startswith(prefix):
            return family
    return str(provider or "").strip().lower() or None


class ScriptWriter(NamedTuple):
    """One model that wrote text the shipped script carries, and the doc field that records it."""

    model_id: str
    family: str | None
    field: str


def script_writers(doc: Mapping[str, Any]) -> list[ScriptWriter]:
    """Every model the job doc records as a writer of its shipped script; empty when it records none."""
    stages = doc.get("stages") if isinstance(doc, Mapping) else None
    script = stages.get("script") if isinstance(stages, Mapping) else None
    if not isinstance(script, Mapping):
        return []

    def writer(model_key: str, provider_key: str) -> ScriptWriter | None:
        model = str(script.get(model_key) or "").strip()
        if not model:
            return None
        return ScriptWriter(model, model_family(model, script.get(provider_key)), f"stages.script.{model_key}")

    take = writer("model_served", "model_served_provider") or writer("model_chosen", "model_provider")
    expansion = writer("expansion_model_served", "expansion_model_served_provider")
    return [w for w in (take, expansion) if w is not None]
