"""A restrained piece is judged on the text its voice was sent, not on its script.

The tags a voice speaks are written after the script (a line director, breath marks, the TTS
adapter), so a script can be clean while every turn is sent opening on ``[surprised]`` or carrying
a ``[sigh]``. ``audio.no_excited_tags_in_restrained_genre`` read the script with a vocabulary of six
words and reported 0 of 15 on a job whose 15 turns were all sent opening on a tag. It now reads
``tts_segment_logs[].text_sent``. Every line below is synthetic: the tag pattern of that job, none
of its words.

What a turn may be sent is the producer's voice tag rule (kitesforu-workers ``tts/voice_tag_budget.py``, copied in
``kitesforu_qa.voice_tag_rule``): a restrained piece opens every turn on a word and carries at most a breath between
sentences, and Inworld 1.5 is never sent a breath or a sigh. The script is read too: a voice that takes its emotion
outside the text (OpenAI, Gemini, Google) is sent clean text and still performs the script's emotion.
"""
import pytest

from kitesforu_qa.harness import Artifact, run_dimension
from kitesforu_qa.voice_tag_rule import tag_violations

CHECK = "audio.no_excited_tags_in_restrained_genre"

# The pattern: every turn opens on a tag; fear, laughter and a sigh in an explainer.
PERFORMED = [
    "[surprised] [breathe] so the kettle boils before the alarm goes off. [breathe] It always does.",
    "[happy] [sigh] But then why does the lid rattle? [breathe] If the water is still, what moves it?",
    "[fearful] So even a quiet pot can spill over, and then the stove goes out?",
    "[laughing] check the timer. Always.",
    "[happy] That is the trick. Cheap A.I. [breathe] tools need a second look.",
]
# What the voice passes now send a restrained piece on ElevenLabs: words, and at most a breath between sentences.
BUDGETED = [
    "So the kettle boils before the alarm goes off. It always does.",
    "But then why does the lid rattle? [breath] If the water is still, what moves it?",
    "So even a quiet pot can spill over, and then the stove goes out?",
    "Check the timer. Always.",
    "That is the trick. Cheap A.I. tools need a second look.",
]


def _doc(sent, script_text="A clean script line with no tags.", *, provider="inworld", model=None,
         genre="educational", emotion="curious", times=3):
    rows = [{"index": i, "provider": provider, "model": model, "text_sent": t} for i, t in enumerate(sent * times)]
    return {
        "job_id": "synthetic-restrained",
        "status": "completed",
        "episode_profile": {"genre": genre},
        "audio_config": {"content_type": genre},
        "outputs": {"script": {"dialogue": [
            {"speaker": "Host1", "text": script_text, "emotion": emotion} for _ in range(max(1, len(rows)))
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
    issues, sr = _result(_doc(BUDGETED, provider="elevenlabs", model="eleven_v3"))
    assert not issues, sr.issues


@pytest.mark.parametrize("tag", ["[yells]", "[tense]", "[sarcastic]", "[snorts]", "[nervously]", "[urgently]",
                                 "[curious]", "[thoughtful]", "[breathless]", "[out of breath]"])
def test_any_tag_but_a_breath_inside_a_turn_breaks_a_restrained_piece(tag):
    """Mid-turn, after the first word: no tag of any vocabulary is a restrained piece's, and a direction that mentions
    a breath is an emotion tag, not a breath."""
    issues, sr = _result(_doc([f"Point one is plain. {tag} Then it continues."], provider="elevenlabs",
                              model="eleven_v3", times=10))
    assert issues, sr.issues


@pytest.mark.parametrize("line, broken", [
    ("Rates rose today. [breath] Then they fell.", False),
    ("Cheap A.I. tools [breath] need a second look. They do.", True),
    ("Cheap A.I. [breath] tools need a second look. They do.", True),
    ("Rates [breath] rose today. Then they fell.", True),
    ("[breath] Rates rose today. Then they fell.", True),
])
def test_a_breath_stands_only_between_two_sentences(line, broken):
    assert bool(tag_violations(line, provider="elevenlabs", model="eleven_v3", restrained=True)) is broken
    issues, sr = _result(_doc([line], provider="elevenlabs", model="eleven_v3", times=10))
    assert bool(issues) is broken, sr.issues


@pytest.mark.parametrize("model", [None, "inworld-tts-1.5-max", "inworld-tts-1.5-mini"])
def test_inworld_1_5_is_never_sent_a_breath_or_a_sigh(model):
    for line in ("Rates rose today. [breath] Then they fell.", "Rates rose today. [sighs] Then they fell."):
        issues, sr = _result(_doc([line], provider="inworld", model=model, times=10))
        assert issues, (model, line, sr.issues)
    assert tag_violations("What a goal! [sigh] Again.", provider="inworld", model=model, restrained=False), \
        "in every register"


def test_an_open_piece_keeps_the_tag_that_leads_a_line():
    """Sports is not restrained in the producer: a turn may open on a tag, on every provider."""
    sent = ["[excited] What a goal, and the crowd is up!"]
    issues, sr = _result(_doc(sent, provider="elevenlabs", model="eleven_v3", genre="sports", times=10))
    assert not issues, sr.issues
    assert tag_violations(sent[0], provider="inworld", model=None, restrained=False) == []
    assert tag_violations(sent[0], provider="inworld", model=None, restrained=True), "the same line, restrained"


@pytest.mark.parametrize("provider", ["openai", "gemini", "google"])
def test_a_voice_that_takes_emotion_outside_the_text_is_judged_on_the_scripts_emotion_too(provider):
    """Sent clean text, it still performs the script's emotion: an excited script fails though no tag was sent."""
    clean = ["The kettle boils before the alarm goes off. It always does."]
    issues, sr = _result(_doc(clean, provider=provider, emotion="excited", times=10))
    assert issues, sr.issues
    issues_calm, sr_calm = _result(_doc(clean, provider=provider, emotion="curious", times=10))
    assert not issues_calm, ("POSITIVE CONTROL: the same voice with a calm script passes", sr_calm.issues)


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
