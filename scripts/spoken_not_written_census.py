#!/usr/bin/env python3
"""How many stored jobs does the acceptance gate's "spoken, not written" rule flag? $0, read-only.

    python3 scripts/spoken_not_written_census.py --since 2026-10-01 [--limit 3000]

Each job is judged by the gate's own functions (``acceptance_gate.py``), so a change to its floors or its
give-backs shows up here by running this on both arms. It prints how many jobs were scanned and how many could be
judged: a zero among jobs with no transcript says nothing about what was heard.

``created_at`` is mixed-type in ``podcast_jobs``; the range filter returns only the rows that hold a timestamp.
Rows owned by a user id starting with "test" are our own traffic and are counted apart; ``owners``
is how many different accounts the other rows come from.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import acceptance_gate as gate  # noqa: E402

#: Every job field the gate's functions in :func:`judge` read: a job selected without one is judged as another job.
FIELDS = ["user_id", "outputs.script.dialogue", "stages.`job-audio`.qa.pronunciation", "audio_config.content_type",
          "preferences._story_engine", "completed_at"]


def judge(job: dict[str, Any]) -> dict[str, Any] | None:
    """The gate's counts for one job, or None when the pronunciation check left nothing to judge."""
    pron = (((job.get("stages") or {}).get("job-audio") or {}).get("qa") or {}).get("pronunciation")
    if not isinstance(pron, dict) or pron.get("skipped") or pron.get("enabled") is False:
        return None
    if not str(pron.get("transcript") or "").strip() or not pron.get("word_count_reference"):
        return None
    return {
        "insertions": int(pron.get("insertions") or 0),
        "words": int(pron["word_count_reference"]),
        "numbers_spelled": gate._spelled_number_insertions(job, pron),
        "delivery": gate._delivery_insertions(job, pron),
        "spoken_not_written": bool(gate._spoken_not_written_issues(job)),
        "spelled_out": any(i["sev"] == "MAJOR" for i in gate._spelled_word_issues(job)),
    }


def summarize(jobs: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """The counts over (id, job) pairs, our own test traffic apart from everyone else's."""
    groups = {who: {"owners": set(), "scanned": 0, "judged": 0, "spoken_not_written": 0, "spelled_out": 0, "given_back_jobs": 0,
                    "flagged": []} for who in ("users", "test")}
    for job_id, job in jobs:
        group = groups["test" if str(job.get("user_id") or "").startswith("test") else "users"]
        group["scanned"] += 1
        group["owners"].add(str(job.get("user_id") or ""))
        row = judge(job)
        if row is None:
            continue
        group["judged"] += 1
        group["spoken_not_written"] += row["spoken_not_written"]
        group["spelled_out"] += row["spelled_out"]
        group["given_back_jobs"] += bool(row["numbers_spelled"] or row["delivery"])
        if row["spoken_not_written"] or row["spelled_out"]:
            group["flagged"].append({"job": job_id[:8], **row})
    for group in groups.values():
        group["owners"] = len(group["owners"])
    return groups


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--since", required=True, help="first day, YYYY-MM-DD (UTC)")
    parser.add_argument("--limit", type=int, default=3000)
    args = parser.parse_args()

    from google.cloud import firestore
    from google.cloud.firestore_v1.base_query import FieldFilter

    since = datetime.fromisoformat(args.since).replace(tzinfo=timezone.utc)
    query = (firestore.Client(project="kitesforu-dev").collection("podcast_jobs")
             .where(filter=FieldFilter("created_at", ">=", since)).order_by("created_at")
             .select(FIELDS).limit(args.limit))
    jobs = [(snap.id, snap.to_dict() or {}) for snap in query.stream()]
    print(json.dumps({"since": args.since, "limit_reached": len(jobs) >= args.limit, **summarize(jobs)}, indent=1))


if __name__ == "__main__":
    main()
