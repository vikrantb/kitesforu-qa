"""``rows.DOOR_FIELDS`` is a hand copy of each door's create-request fields; this pins it to the models themselves.

A row whose preference the request model does not declare would freeze, and later create, a different job from the
one it describes (the model drops the key without an error), so a field added to or removed from a model must move
the copy too. The models are read from each repo's ``origin/main`` by their class body (every one is a flat
``BaseModel``), never imported: this repo does not depend on them. Offline and $0; skipped, not passed, when no
checkout of a repo is found.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kitesforu_qa.prompt_eval.rows import DOOR_FIELDS

QA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(QA / "scripts"))
from verification_job import WORKERS_REPO_DEFAULT  # noqa: E402

#: door -> (repo env override, repo directory name, file on origin/main, class)
REQUEST_MODELS = {
    "podcasts": ("KFU_SCHEMAS_REPO", "kitesforu-schemas", "src/kitesforu_schemas/models.py", "CreateJobRequest"),
    "courses": ("KFU_SCHEMAS_REPO", "kitesforu-schemas", "src/kitesforu_schemas/models.py", "CreateCourseRequest"),
    "classes": ("KFU_SCHEMAS_REPO", "kitesforu-schemas", "src/kitesforu_schemas/models.py", "CreateClassRequest"),
    "writeups": ("KFU_SCHEMAS_REPO", "kitesforu-schemas", "src/kitesforu_schemas/models.py", "CreateWriteupRequest"),
    "interview-prep": ("KFU_API_REPO", "kitesforu-api", "src/api/routes/interview_prep/crud.py",
                       "CreateInterviewPrepRequest"),
}
#: Fields a door carries that are not in its body model: the row's own ``topic`` is never a preference, and
#: ``short_video`` is the podcasts door's query parameter (``?short_video=true``).
NOT_A_PREFERENCE = frozenset({"topic"})
QUERY_PARAMETERS = {"podcasts": frozenset({"short_video"})}


def _repo(env: str, name: str) -> Path:
    return Path(os.environ.get(env, "").strip() or Path(WORKERS_REPO_DEFAULT).parent / name)


def declared_fields(source: str, class_name: str) -> frozenset[str]:
    """The annotated fields in ``class_name``'s body; refuses a class that inherits fields from another model."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            bases = [ast.unparse(base) for base in node.bases]
            assert bases == ["BaseModel"], f"{class_name} inherits from {bases}: its fields are not all in its body"
            return frozenset(stmt.target.id for stmt in node.body
                             if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name))
    raise AssertionError(f"no class {class_name}")


def test_every_door_has_a_request_model():
    assert set(REQUEST_MODELS) == set(DOOR_FIELDS)


@pytest.mark.parametrize("door", sorted(REQUEST_MODELS))
def test_the_door_fields_are_the_request_models_own(door):
    env, name, path, class_name = REQUEST_MODELS[door]
    repo = _repo(env, name)
    shown = subprocess.run(["git", "-C", str(repo), "show", f"origin/main:{path}"], capture_output=True, text=True)
    if shown.returncode != 0:
        pytest.skip(f"no {name} checkout with origin/main:{path} at {repo} (set {env}): SKIPPED, not passed")
    declared = declared_fields(shown.stdout, class_name) - NOT_A_PREFERENCE
    assert DOOR_FIELDS[door] - QUERY_PARAMETERS.get(door, frozenset()) == declared, (
        f"{door}: only in DOOR_FIELDS {sorted(DOOR_FIELDS[door] - declared - QUERY_PARAMETERS.get(door, set()))}, "
        f"only in {class_name} {sorted(declared - DOOR_FIELDS[door])}"
    )


def test_a_class_that_inherits_its_fields_is_refused():
    with pytest.raises(AssertionError, match="inherits"):
        declared_fields("class A(Base):\n    x: int\n", "A")
