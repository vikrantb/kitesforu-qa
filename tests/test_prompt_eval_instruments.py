"""The $0 instruments measure length against budget, copied template phrases and names the material lacks."""

import dataclasses

import pytest
from synthetic_eval_fixtures import write_material, write_output

from kitesforu_qa.prompt_eval.copied_phrases import count_copied_phrases, load_phrases, normalise
from kitesforu_qa.prompt_eval.fixtures import open_arm
from kitesforu_qa.prompt_eval.instruments import measure_outputs, render_measurements
from kitesforu_qa.prompt_eval.length_budget import (
    WordBudget,
    measure_length,
    word_budget,
    word_count,
)
from kitesforu_qa.prompt_eval.rows import Length, load_rows, select_rows
from kitesforu_qa.prompt_eval.unsourced_names import unsourced_names

ROWS = {r.id: r for r in load_rows()}
PHRASES = load_phrases()


def test_the_budget_is_the_workers_own_for_a_short_an_episode_and_a_writeup():
    """The workers' compute_word_budget numbers for these rows (re-derived under the workers interpreter by
    test_prompt_eval_length_matches_the_workers.py): fallback pace, default planned non-speech, ±10% short band."""
    assert word_budget(ROWS["short-ai-next-word"]) == WordBudget(79, 71, 87)        # 36 s born-short
    assert word_budget(ROWS["short-ai-agents"]) == WordBudget(115, 104, 127)        # 60 s born-short
    assert word_budget(ROWS["short-vaccine-duo"]) == WordBudget(109, 93, 125)       # a 16:9 minute is an episode
    assert word_budget(ROWS["long-duo-ai-explainer"]) == WordBudget(1827, 1553, 2101)
    assert word_budget(ROWS["writeup-linkedin"]) == WordBudget(250, 212, 288)


def test_length_is_inside_only_between_the_workers_floor_and_ceiling():
    row = ROWS["writeup-linkedin"]
    assert measure_length(row, "word " * 250).inside_band
    assert measure_length(row, "word " * 288).inside_band and not measure_length(row, "word " * 289).inside_band
    assert measure_length(row, "word " * 212).inside_band and not measure_length(row, "word " * 211).inside_band
    assert measure_length(row, "word " * 100).ratio == 0.4
    short = ROWS["short-ai-next-word"]                                       # ±10%, not ±15%
    assert measure_length(short, "word " * 87).inside_band and not measure_length(short, "word " * 88).inside_band
    assert measure_length(short, "word " * 71).inside_band and not measure_length(short, "word " * 70).inside_band


def test_a_row_whose_length_has_no_planned_non_speech_is_refused():
    row = dataclasses.replace(ROWS["long-debate"], length=Length(seconds=420))
    with pytest.raises(ValueError, match="no planned non-speech for a 420 s ask"):
        word_budget(row)


def test_words_are_counted_in_a_script_without_letter_case():
    assert word_count("मानसून कैसे बनता है?") == 4
    assert word_count("Well-known — fact, isn't it?") == 4


def test_copied_phrases_are_counted_through_case_quotes_and_dashes():
    text = ("Wait– that's odd. WAIT — again. Here’s the thing: you might think it's simple, "
            "but actually it isn't. Before the next lesson, Fleming, back in 1928. waiter — no.")
    counts = count_copied_phrases(text, PHRASES)
    assert counts["wait —"] == 2
    assert counts["here's the thing"] == 1
    assert counts["you(?:'d| might) think"] == 1
    assert counts["but actually"] == 1
    assert counts["before (?:the )?next (?:episode|lesson)"] == 1
    assert counts[", back in (?:1[0-9]|20)[0-9]{2}\\b"] == 1
    assert sum(counts.values()) == 7


def test_a_phrase_matches_only_as_whole_words():
    assert count_copied_phrases("I loved that, and I love thatch.", PHRASES) == {}
    assert count_copied_phrases("We await — the bus. Hi love that.", PHRASES) == {}
    assert normalise("A–B -- C - D") == "a — b — c — d"


def test_every_seeded_phrase_cites_its_census_source():
    assert len(PHRASES) >= 20
    assert all(p.source for p in PHRASES)


def test_names_the_material_lacks_are_listed_and_sourced_ones_are_not():
    material = "Alexander Fleming noticed mould in London in 1928. Howard Florey and Ernst Chain purified it."
    text = ("In 1928 Alexander Fleming saw it. Then Dr. Noah Reyes said Fleming's dish was odd. "
            "“Look,” said Howard Florey. The AI and DNA in London were fine, I'm sure. "
            "We heard Sam laugh, and Priya Nair agreed.")
    assert unsourced_names(text, material, frozenset({"Sam"})) == ["Dr Noah Reyes", "Priya Nair"]


def test_a_sentence_initial_name_is_skipped_and_said_to_be():
    assert unsourced_names("Margaret walked in.", "") == []
    assert unsourced_names("Then Margaret walked in.", "") == ["Margaret"]


def test_the_instruments_run_over_every_output_and_report_the_n(tmp_path):
    fixtures = tmp_path / "fixtures"
    write_material(fixtures, "long-solo-documentary", research="Alexander Fleming and Howard Florey, 1928, London.")
    write_output(fixtures, "arm-one", "long-solo-documentary", "1",
                 [("Narrator", "Here's the thing: in 1928 Alexander Fleming came back to London."),
                  ("Narrator", "His assistant, young Tom Briggs, had left a window open.")])
    write_output(fixtures, "arm-one", "long-solo-documentary", "2", [("Narrator", "word " * 1214)])
    write_output(fixtures, "arm-one", "long-debate", "1", [("Host1", "Picture this. Picture this."), ("Host2", "ok")])
    rows = select_rows(load_rows(), ["long-solo-documentary", "long-debate"])
    report = measure_outputs(rows, [open_arm(fixtures / "arms", "arm-one")], fixtures, PHRASES)
    assert report["n_outputs"] == 3
    first = next(o for o in report["outputs"] if o["row"] == "long-solo-documentary" and o["sample"] == "1")
    assert first["unsourced_names"] == ["Tom Briggs"]
    assert first["copied_phrases"] == {"total": 1, "by_phrase": {"here's the thing": 1}}
    assert first["material_files"] == ["research.md"]
    second = next(o for o in report["outputs"] if o["sample"] == "2")
    assert second["words"] == 1214 and second["inside_band"] and second["length_ratio"] == 1.0
    assert second["band"] == [1032, 1396]
    summary = report["by_arm"]["arm-one"]
    assert summary["n_outputs"] == 3 and summary["rows"] == 2 and summary["copied_phrases_total"] == 3
    assert summary["outputs_measured_without_frozen_material"] == 1
    text = render_measurements(report)
    assert "n=3" in text and "checked against the request alone" in text


@pytest.mark.parametrize("row_id", ["lesson-interview-prep"])
def test_a_rows_text_preferences_count_as_material(tmp_path, row_id):
    fixtures = tmp_path / "fixtures"
    write_output(fixtures, "arm-one", row_id, "1", [("Host1", "So, your SQL course helped, and then Excel did too.")])
    report = measure_outputs(select_rows(load_rows(), [row_id]), [open_arm(fixtures / "arms", "arm-one")],
                             fixtures, PHRASES)
    assert report["outputs"][0]["unsourced_names"] == []


def test_a_null_text_beside_a_pattern_is_a_pattern_phrase(tmp_path):
    path = tmp_path / "phrases.yaml"
    path.write_text("phrases:\n  - {text: null, pattern: 'x+', source: s}\n")
    (phrase,) = load_phrases(path)
    assert phrase.name == "x+" and phrase.regex.pattern == "x+"


@pytest.mark.parametrize("body", [
    "phrases:\n  - {text: null, pattern: null, source: s}\n",
    "phrases:\n  - {pattern: '(unclosed', source: s}\n",
    "phrases: [\n",
])
def test_a_phrase_file_that_cannot_be_read_raises_a_phrase_error(tmp_path, body):
    from kitesforu_qa.prompt_eval.copied_phrases import PhraseError

    path = tmp_path / "phrases.yaml"
    path.write_text(body)
    with pytest.raises(PhraseError):
        load_phrases(path)
