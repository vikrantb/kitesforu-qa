"""The dangling-reference instrument flags a numbered item whose earlier items never came. Synthetic texts only."""

from kitesforu_qa.prompt_eval.dangling_references import dangling_references


def test_a_complete_numbered_list_is_clean():
    text = ("A lock does three jobs. Job one: it agrees a key. Job two: it proves who sent it. "
            "Job three: it scrambles the data.")
    assert dangling_references(text) == []


def test_job_three_with_no_job_one_or_two_and_the_broken_promise_are_both_flagged():
    issues = dangling_references("A lock does three different jobs. Job three: it scrambles the data.")
    assert issues == ["'Job three' with no job [1, 2] before it", "promises 'three different jobs' then numbers 1"]


def test_an_opening_ordinal_needs_the_ones_before_it():
    assert dangling_references("First, find the leak. Second, shut the valve.") == []
    assert dangling_references("Second, shut the valve. Then call the plumber.") == [
        "'Second' opens a sentence with no ordinal [1] before it"]


def test_a_promised_list_that_starts_past_one_is_flagged():
    issues = dangling_references("There are two reasons. Reason two: cost. Reason three: time.")
    assert "promises 'two reasons' but its numbered list starts at 2" in issues


def test_an_unnumbered_list_is_not_a_broken_one():
    assert dangling_references("There are three things to know: it is cheap, it is fast, and it is safe.") == []


def test_numbering_is_kept_per_family_across_speaker_lines():
    text = "Step one: listen.\nStep two: line the pipe.\nPart one of the story ends here. Step three: replace it."
    assert dangling_references(text) == []
