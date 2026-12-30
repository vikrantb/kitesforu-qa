"""Names the job a ``POST /v1/create/execute`` reply says it created.

The api answers ``ExecuteResponse``: ``{content_id, content_type, redirect_url, ...}`` (kitesforu-api
``routes/smart_create.py``), and for podcast content ``content_id`` is the job id. A content refusal is a 200 too, with
``content_id: ""`` and ``content_type: "refused"``, and it creates nothing. Older replies named the job ``job_id``,
``id``, ``job.{id,job_id}`` or ``jobs[0]``; they are read in the order ``scripts/canary_loop.py`` always read them.
Standard library only.
"""
from __future__ import annotations

from typing import Any


def created_job_id(reply: Any) -> str:
    """The id of the job ``reply`` names, or ``""`` when it names none (a refusal, or a shape this does not know)."""
    if not isinstance(reply, dict):
        return ""
    job_id = reply.get("job_id") or reply.get("content_id") or reply.get("id")
    if not job_id and isinstance(reply.get("job"), dict):
        job_id = reply["job"].get("id") or reply["job"].get("job_id")
    if not job_id and isinstance(reply.get("jobs"), list) and reply["jobs"]:
        first = reply["jobs"][0]
        if isinstance(first, dict):
            job_id = first.get("id") or first.get("job_id")
        elif isinstance(first, str):
            job_id = first
    return str(job_id) if job_id else ""
