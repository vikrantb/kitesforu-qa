"""The arithmetic instrument flags a worked sum stated wrongly, in digits or in words. Synthetic texts only."""

import pytest

from kitesforu_qa.prompt_eval.arithmetic_claims import numbers_as_digits, wrong_sums


@pytest.mark.parametrize("text", [
    "So the public number is 2049 = 7 x 11.",                        # result first, digits
    "Secret for 30 + 10 years means you start 20 years before.",      # a sum carried to a conclusion
    "Thirty plus ten is twenty.",                                     # words
    "Add those together. If a bridge must stand for thirty years, and building it needs ten years, then the "
    "planning had to begin twenty years ahead.",                     # if ..., then ..., in words
    "Seventeen times twenty-three is three hundred and ninety-two.",
])
def test_a_wrong_sum_is_flagged(text):
    assert len(wrong_sums(text)) == 1, wrong_sums(text)


@pytest.mark.parametrize("text", [
    "Multiply them: 17 x 23 = 391.",
    "391 equals 17 times 23.",
    "Add them up: thirty years plus ten years means you start forty years before.",
    "Ten divided by three is 3.33.",
    "She spent 3 years in Paris and 2 years in Rome together, then 4 years in London.",   # a sequence, not a sum
    "It burns about 200 tons of fuel a day and carries 20,000 boxes.",
    "In 2024 the lab published three standards.",
])
def test_a_right_sum_or_a_plain_number_passes(text):
    assert wrong_sums(text) == []


def test_one_wrong_sum_read_by_two_shapes_counts_once():
    assert len(wrong_sums("30 years + 10 years = 50 years.")) == 1
    assert len(wrong_sums("Add them up: 30 years plus 10 years is 50 years.")) == 1


def test_the_worked_answer_is_reported_beside_the_claim():
    (claim,) = wrong_sums("Secret for 30 + 10 years means you start 20 years before.")
    assert claim.worked == "30 + 10 = 40 years, not 20"


def test_spelled_numbers_become_digits():
    assert numbers_as_digits("one hundred and five, twenty-five, thirty years") == "105, 25, 30 years"
    assert numbers_as_digits("two thousand and twenty-six") == "2026"
