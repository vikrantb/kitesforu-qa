"""The asks instrument says which must-include asks a script delivers. Synthetic asks and scripts only."""

from kitesforu_qa.prompt_eval.asks_delivered import asks_delivered

ASKS = [
    "use recent sources and some older in-depth ones",
    "make a calm 12 minute episode",
    "Subscribe and share it with a neighbour",
    "Say the city's figures are estimates and this is our reading of them",
    "Tell listeners to check their own water meter",
    "the three reservoirs",
]
SAYS_NOTHING = "The city published new figures. There are three reservoirs now. That is the story."
SAYS_ALL = ("The city published new figures. There are three reservoirs now. The city's figures are estimates, and "
            "this is our reading of them. Check your own water meter before you trust anyone, us included. If this "
            "helped, subscribe, and share it with a neighbour.")


def test_each_ask_is_sorted_into_its_kind():
    kinds = [a.kind for a in asks_delivered(ASKS, SAYS_NOTHING).asks]
    assert kinds == ["form", "form", "call-to-action", "say", "say", "subject"]


def test_a_script_that_says_none_of_the_spoken_asks_misses_all_three():
    report = asks_delivered(ASKS, SAYS_NOTHING)
    assert report.tally("say", "call-to-action") == (0, 3)
    assert report.tally("subject") == (1, 1)
    assert report.not_checkable == 2


def test_a_script_that_says_them_delivers_all_three():
    assert asks_delivered(ASKS, SAYS_ALL).tally("say", "call-to-action") == (3, 3)


def test_a_ticked_end_cta_covers_the_parts_it_names_and_only_those():
    cta = ["ask viewers to like, subscribe and say what more they want us to create"]
    assert asks_delivered(cta, "The end.", ["like", "subscribe", "comment"]).tally("call-to-action") == (1, 1)
    partial = asks_delivered(cta, "The end.", ["subscribe"])
    assert partial.tally("call-to-action") == (0, 1)
    assert "lacks ['comment', 'like']" in partial.asks[0].how


def test_a_spoken_ask_needs_its_words_together_not_scattered():
    scattered = "The city spoke. " + "Filler sentence here. " * 5 + "Those figures are estimates. " + \
        "Filler sentence here. " * 5 + "Our reading differs."
    report = asks_delivered(["Say the city's figures are estimates and this is our reading of them"], scattered)
    assert report.tally("say") == (0, 1)


def test_a_typo_in_a_subject_is_a_miss_the_report_shows():
    report = asks_delivered(["begin with the orchard's histroy", "the harvst at the orchard"], "The orchard's harvest.")
    assert [a.kind for a in report.asks] == ["form", "subject"]
    assert report.asks[1].delivered is False and "harvst" in report.asks[1].how
