"""Only a number the reference writes in digits, heard spelled out, is taken out of the insertions. Synthetic text."""

from kitesforu_qa.number_spelling import normalised_words, spelled_number_insertions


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
