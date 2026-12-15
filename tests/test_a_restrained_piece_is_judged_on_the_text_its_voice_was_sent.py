"""A restrained piece is judged on the text its voice was sent, not on its script.

The tags a voice speaks are written after the script (a line director, breath marks, the TTS
adapter), so a script can be clean while every turn is sent opening on ``[surprised]`` or carrying
a ``[sigh]``. ``audio.no_excited_tags_in_restrained_genre`` read the script with a vocabulary of six
words and reported 0 of 15 on a job whose 15 turns were all sent opening on a tag. It now reads
``tts_segment_logs[].text_sent``. Every line below is synthetic: the tag pattern of that job, none
of its words.
"""
from kitesforu_qa.harness import Artifact, run_dimension

CHECK = "audio.no_excited_tags_in_restrained_genre"

# The pattern: every turn opens on a tag; fear, laughter and a sigh in an explainer.
PERFORMED = [
    "[surprised] [breathe] so the kettle boils before the alarm goes off. [breathe] It always does.",
    "[happy] [sigh] But then why does the lid rattle? [breathe] If the water is still, what moves it?",
    "[fearful] So even a quiet pot can spill over, and then the stove goes out?",
    "[laughing] check the timer. Always.",
    "[happy] That is the trick. Cheap A.I. [breathe] tools need a second look.",
]
# What the voice passes now send a restrained piece: words, and at most a breath between sentences.
BUDGETED = [
    "So the kettle boils before the alarm goes off. It always does.",
    "But then why does the lid rattle? [breath] If the water is still, what moves it?",
    "So even a quiet pot can spill over, and then the stove goes out?",
    "Check the timer. Always.",
    "That is the trick. Cheap A.I. tools need a second look.",
]


def _doc(sent, script_text="A clean script line with no tags."):
    rows = [{"index": i, "provider": "inworld", "text_sent": t} for i, t in enumerate(sent * 3)]
    return {
        "job_id": "synthetic-restrained",
        "status": "completed",
        "episode_profile": {"genre": "educational"},
        "audio_config": {"content_type": "explainer"},
        "outputs": {"script": {"dialogue": [
            {"speaker": "Host1", "text": script_text, "emotion": "curious"} for _ in range(15)
        ]}},
        "tts_segment_logs": rows,
    }


def _result(doc):
    sr = run_dimension(Artifact.from_doc(doc), "audio-mix")
    return [i for i in sr.issues if CHECK in i], sr


def test_a_piece_sent_performed_fails_though_its_script_is_clean():
    issues, sr = _result(_doc(PERFORMED))
    assert issues, sr.issues


def test_the_same_piece_sent_budgeted_passes():
    issues, sr = _result(_doc(BUDGETED))
    assert not issues, sr.issues


def test_a_job_with_no_sent_text_is_judged_on_its_script_as_before():
    """POSITIVE CONTROL for the fallback: the script's own [excited] tag still fails it."""
    doc = _doc([], script_text="[excited] Rates rose again today.")
    doc["tts_segment_logs"] = []
    issues, sr = _result(doc)
    assert issues, sr.issues
    doc_clean = _doc([])
    doc_clean["tts_segment_logs"] = []
    issues_clean, _ = _result(doc_clean)
    assert not issues_clean
