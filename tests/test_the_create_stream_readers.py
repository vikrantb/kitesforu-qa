"""The create api's two wire shapes every qa client reads, in one place each: its event stream and the execute reply.

``kitesforu_qa.event_stream`` and ``kitesforu_qa.execute_reply`` hold what ``scripts/canary_loop.py`` did inline, so
every qa client of the create api reads the stream and names the job the same way. Synthetic data only: this
repository is public. Offline and $0.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

QA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(QA / "scripts"))
from kitesforu_qa.event_stream import json_events  # noqa: E402
from kitesforu_qa.execute_reply import created_job_id  # noqa: E402


def test_the_stream_reader_reads_frames_split_across_chunks_and_skips_what_is_not_an_event():
    chunks = ['data: {"type": "progress", "step": "pur', 'pose"}\n', '\ndata: not json\n\n', ': a comment\n\n',
              'data: [1, 2]\n\ndata:\n\nevent: x\ndata: {"type": "brief"}\n\ndata: {"type": "late"}']
    assert list(json_events(chunks)) == [{"type": "progress", "step": "purpose"}, {"type": "brief"}]


def test_the_execute_reply_names_its_job_and_a_refusal_names_none():
    assert created_job_id({"content_id": "job_test_1", "content_type": "podcast"}) == "job_test_1"
    assert created_job_id({"content_id": "", "content_type": "refused", "refusal_message": "no"}) == ""
    assert created_job_id({"job": {"job_id": "job_test_2"}}) == "job_test_2"
    assert created_job_id({"jobs": ["job_test_3"]}) == "job_test_3"
    assert created_job_id(None) == "" and created_job_id({}) == ""


def test_the_canary_reads_its_stream_with_the_shared_reader():
    """canary_loop's own SSE loop and job-id ladder moved to kitesforu_qa: its intake still stops on the first terminal
    event, and a stream that ends without one still raises."""
    canary = pytest.importorskip("canary_loop", reason="canary_loop needs requests, playwright and firestore")

    class Resp:
        def __init__(self, chunks):
            self._chunks = chunks

        def iter_content(self, **_kw):
            return iter(self._chunks)

    ev = canary.parse_sse_to_terminal(Resp(['data: {"type": "progress"}\n\ndata: {"type": "ques',
                                            'tions", "session_id": "s1"}\n\ndata: {"type": "error"}\n\n']))
    assert ev == {"type": "questions", "session_id": "s1"}
    with pytest.raises(RuntimeError, match="without a terminal event"):
        canary.parse_sse_to_terminal(Resp(['data: {"type": "progress"}\n\n']))
    assert canary.json_events is json_events and canary.created_job_id is created_job_id
