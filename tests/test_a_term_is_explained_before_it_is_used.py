"""The term instrument flags a term heard before its meaning, and passes one whose meaning comes first.

Every text here is synthetic (this repo is public). The two long texts mirror two shapes: an episode that names its
jargon and never explains it, and a short that describes each thing and only then names it ("That's ballast.").
"""

import pytest

from kitesforu_qa.prompt_eval.terms_before_meaning import (
    is_rare,
    merge_keys,
    terms_before_meaning,
)

JARGON_FIRST = (
    "The agency issued a warning. Public-key systems like RSA and Diffie-Hellman protect your bank. "
    "Shor's algorithm breaks them. Grover's algorithm gives only a quadratic speedup against symmetric keys. "
    "NIST published FIPS 203, FIPS 204 and FIPS 205. ML-KEM handles the exchange and ML-DSA signs. "
    "An RSA-2048 key is long. Lattice problems resist the attack. Move your VPNs and TLS first."
)
MEANING_FIRST = (
    "Light a burner under a big cloth bag and the air inside warms up. Warm air is lighter than the cold air "
    "around it, so the bag lifts off the field. The pilot carries sacks of sand and tips one out to climb. "
    "That's ballast. Too much heat would scorch the cloth, so a dial by the burner shows how hot it is and the pilot "
    "keeps the needle under a red mark. That's the redline."
)


def test_a_jargon_first_text_is_flagged_term_by_term():
    report = terms_before_meaning(JARGON_FIRST)
    assert report.unexplained[:4] == ["RSA", "Diffie-Hellman", "Shor's algorithm", "Grover's algorithm"]
    assert {"NIST", "FIPS 203", "ML-KEM", "ML-DSA", "symmetric", "TLS"} <= set(report.unexplained)
    assert len(report.unexplained) >= 12


def test_a_meaning_first_text_flags_nothing_and_counts_its_names_as_explained():
    report = terms_before_meaning(MEANING_FIRST)
    assert report.unexplained == []
    assert "ballast" in report.explained


def test_duplicates_merge_on_their_head_word():
    merged = terms_before_meaning(JARGON_FIRST).merged
    assert merged["RSA"] == ["RSA", "RSA-2048"]
    assert merged["FIPS 203"] == ["FIPS 203", "FIPS 204", "FIPS 205"]
    assert merged["VPNs"] == ["VPNs"]
    assert "algorithm" not in merge_keys("Shor's algorithm"), "two named methods must not merge on 'algorithm'"


def test_a_widened_phrase_merges_on_its_rare_word_not_its_plain_modifier():
    report = terms_before_meaning("A central codebase helps. Every codebase grows. Quadratic gains are rare; "
                                  "a quadratic speedup is modest.")
    assert report.merged.get("central codebase") == ["central codebase", "codebase"]
    assert merge_keys("central codebase") == {"codebase"}


def test_the_audience_line_makes_its_own_words_known():
    text = "Every team ships from one codebase with a rollback plan."
    assert terms_before_meaning(text).unexplained == ["codebase", "rollback"]
    assert terms_before_meaning(text, "engineers who keep one codebase and a rollback plan").unexplained == []


def test_an_all_caps_everyday_word_is_emphasis_not_an_acronym():
    assert terms_before_meaning("This is NOT optional. It NEVER was. That was ABSOLUTELY wrong.").unexplained == []
    assert terms_before_meaning("The NTSB report is out.").unexplained == ["NTSB"]


def test_an_acronym_gpt2_learned_lowercase_is_still_an_acronym():
    assert terms_before_meaning("TCP and SQL decide, and the CPU waits.").unexplained == ["TCP", "SQL", "CPU"]


def test_the_list_holds_its_frequent_band_first():
    from kitesforu_qa.prompt_eval.terms_before_meaning import everyday_words, most_frequent_words
    assert {"not", "never", "every", "wait"} <= most_frequent_words() < everyday_words()
    assert not {"tcp", "sql", "cpu", "api", "usb"} & most_frequent_words()
    assert {"tcp", "sql", "cpu"} <= everyday_words()


@pytest.mark.parametrize("word, rare", [
    ("lattice", True), ("quadratic", True), ("gerrymandering", True),
    ("gateways", False), ("decommissioned", False), ("reinvestment", False), ("encryption", False),
    ("superposition", True),
])
def test_rarity_reads_the_everyday_list_through_common_endings_but_never_splits_compounds(word, rare):
    assert is_rare(word) is rare


def test_a_meaning_built_from_other_unexplained_terms_does_not_count():
    report = terms_before_meaning("FIPS 203 sets the rule. ML-KEM, which is FIPS 203, does the exchange.")
    assert "ML-KEM" in report.unexplained
