"""Only a number the reference writes in digits, heard spelled out, is taken out of the insertions. Synthetic text."""

import pytest

from kitesforu_qa.number_spelling import (
    normalised_words,
    spelled_number_insertions,
    spoken_word_count,
)


def test_a_digit_written_number_heard_spelled_out_is_counted_past_its_one_substitution():
    assert spelled_number_insertions("We met 22 people today.", "We met twenty two people today.") == 1
    assert spelled_number_insertions("Up 1.5% on 1,234.", "Up one point five percent on one thousand two hundred "
                                                          "thirty four.") == 3 + 5


def test_an_and_counts_only_between_two_number_words():
    assert spelled_number_insertions("It cost 105.", "It cost one hundred and five.") == 3
    assert spelled_number_insertions("It cost 105 today.", "It cost one hundred five and more today.") == 2


def test_number_words_that_replace_words_the_script_wrote_are_not_taken_out():
    assert spelled_number_insertions("We met the mayor today.", "We met the twenty two angry people today.") == 0
    assert spelled_number_insertions("We met twenty two people.", "We met twenty two people.") == 0


def test_never_more_than_the_stretch_inserted():
    assert spelled_number_insertions("We met 22 people from the town.", "We met twenty two.") == 0


def test_words_are_normalised_as_the_producer_normalises_them():
    assert normalised_words("Twenty-two people — don't, 1,234!") == ["twenty", "two", "people", "don't", "1234"]


@pytest.mark.parametrize("written, words", [("1,234", 7), ("1.5%", 4), ("$5", 2), ("21st", 2), ("2026", 5), ("42%", 3),
                                            ("1998", 7), ("007", 3), ("100", 3), ("105", 4), ("3,500", 4)])
def test_a_written_number_gives_back_at_most_its_longest_reading(written, words):
    assert spoken_word_count(written) == words


def test_number_words_past_the_digits_longest_reading_still_count():
    assert spelled_number_insertions("Up 5% today.", "Up five percent, and twenty two more today.") == 1
    # "2026" reads at most "two thousand and twenty six": 5 words, so 4 come back and the other 2 still count.
    assert spelled_number_insertions("In 2026 we won.", "In twenty twenty six, or maybe twenty twenty five, we won.") == 4


def test_a_digit_that_is_not_ascii_is_read_and_a_superscript_is_not_a_number():
    assert spoken_word_count("४२") == 2
    assert spoken_word_count("m²") == 1 and spoken_word_count("10⁴") == 3
    assert spelled_number_insertions("Area 5m² today.", "Area five metres squared today.") == 0


def test_a_number_said_three_times_gives_back_one_reading():
    said = "one thousand two hundred thirty four, " * 3
    assert spelled_number_insertions("They lent 1,234 books.", f"They lent {said}books.") == 6


def test_a_price_read_as_dollars_and_cents_is_the_scripts_own_words():
    prices = "$4.99, $3.49, $2.79, $5.29, $6.59"
    heard = ("four dollars and ninety nine cents three dollars and forty nine cents two dollars and seventy nine "
             "cents five dollars and twenty nine cents six dollars and fifty nine cents")
    assert spoken_word_count("$4.99") == 6
    assert spelled_number_insertions(f"Today: {prices}. Done.", f"today {heard} done") == 25


@pytest.mark.parametrize("heard, extra", [
    ("only four ninety nine dollars four ninety nine dollars today", 4),  # said twice in short form: 3 stay counted
    ("only four point nine nine dollars two today", 4),                   # a stray word after the price stays counted
    ("only four dollars and ninety nine cents today", 5),                 # the full read is the script's own words
])
def test_the_cents_reading_is_given_back_only_when_cents_is_heard(heard, extra):
    assert spelled_number_insertions("Only $4.99 today.", heard) == extra


@pytest.mark.parametrize("written, words", [("$1,999.99", 12), ("€2.50", 5), ("4.99", 4), ("$1.5", 4)])
def test_only_money_with_two_decimals_has_a_cents_reading(written, words):
    assert spoken_word_count(written) == words


def test_one_heard_cents_lends_the_longer_reading_to_one_price_only():
    # A short-form price, two stray words, then a price read in full: one "cents", so one price reads long.
    heard = "only four ninety nine dollars two two three dollars and forty nine cents today"
    assert spelled_number_insertions("Only $4.99, $3.49 today.", heard) == 9
    # Both prices read in full: both "cents" are heard and both read long, nothing counted as stray.
    heard = "only four dollars and ninety nine cents three dollars and forty nine cents today"
    assert spelled_number_insertions("Only $4.99, $3.49 today.", heard) == 10
