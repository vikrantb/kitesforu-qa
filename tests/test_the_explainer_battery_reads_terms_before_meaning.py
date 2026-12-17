"""The explainer battery's term check fails jargon named before its meaning and passes meaning-first teaching.

It replaces `defines_terms`, which could not tell a jargon-heavy episode from meaning-first teaching: it counted " is "
and "called" (32 "definition signals" in a jargon-heavy script, 1 in a meaning-first one, so it passed the first and
failed the second). `has_example` stays: it is the battery's one check that an explainer gives an example at all, and
without it an explainer with none passes the battery. Its markers ("for example", "imagine") also fail a script built
entirely of concrete pictures, which carries none. Synthetic docs only.
"""

from kitesforu_qa.harness import Artifact, checks_for, run_dimension

JARGON = ("The agency issued a warning. RSA and Diffie-Hellman protect your bank, and Shor's algorithm breaks them. "
          "Grover's algorithm gives a quadratic speedup against symmetric keys. NIST published FIPS 203. ML-KEM is "
          "the exchange and ML-DSA is the signature. Lattice problems resist it. Move your VPNs and TLS first. "
          "CISA agrees, and the CNSA suite is the target.")
MEANING_FIRST = (
    "Light a burner under a big cloth bag and the air inside warms up. Warm air is lighter than the cold air "
    "around it, so the bag lifts off the field. The pilot carries sacks of sand and tips one out to climb. "
    "That's ballast. Too much heat would scorch the cloth, so a dial by the burner shows how hot it is and the pilot "
    "keeps the needle under a red mark. That's the redline."
)


def _doc(text, minutes, language="en-US", audience=None):
    inputs = {"duration_min": minutes, "language": language}
    if audience:
        inputs["audience"] = audience
    return {"job_id": "synthetic", "status": "completed", "episode_profile": {"genre": "educational"},
            "inputs": inputs, "outputs": {"script": {"dialogue": [{"speaker": "Narrator", "text": text}]}}}


def _term_check(doc):
    result = run_dimension(Artifact.from_doc(doc), "content")
    return next(c for c in result.data["checks"] if c["check_id"] == "explainer.terms_explained_before_use")


def test_jargon_before_meaning_fails_and_meaning_first_passes():
    jargon = _term_check(_doc(JARGON, 2))
    teaching = _term_check(_doc(MEANING_FIRST, 1))
    assert not jargon["passed"] and "RSA" in jargon["evidence"]
    assert teaching["passed"] and teaching["evidence"].startswith("0 terms")
    assert teaching["score"] > jargon["score"]


def test_it_is_advisory_so_it_never_fails_the_batterys_gate():
    with_an_example = _doc(JARGON + " For example, your bank login uses one.", 2)
    assert not _term_check(with_an_example)["passed"] and _term_check(with_an_example)["severity"] == "medium"
    assert run_dimension(Artifact.from_doc(with_an_example), "content").passed


NO_EXAMPLE = ("Inflation is when prices rise across the economy and money buys less. Central banks watch it closely. "
              "A rate rise is the usual answer, because dearer borrowing slows spending.")


def test_an_explainer_with_no_example_fails_the_battery():
    result = run_dimension(Artifact.from_doc(_doc(NO_EXAMPLE, 1)), "content")
    has_example = next(c for c in result.data["checks"] if c["check_id"] == "explainer.has_example")
    assert not has_example["passed"] and has_example["severity"] == "high"
    assert not result.passed
    with_one = run_dimension(Artifact.from_doc(_doc(NO_EXAMPLE + " For example, a loaf that cost two dollars now "
                                                                 "costs three.", 1)), "content")
    assert next(c for c in with_one.data["checks"] if c["check_id"] == "explainer.has_example")["passed"], \
        "POSITIVE CONTROL: the same explainer with an example passes the check"


def test_another_language_is_skipped_not_judged():
    assert _term_check(_doc(JARGON, 2, language="hi-IN"))["skipped"]


def test_the_audience_line_counts_as_known():
    doc = _doc("Every team ships from one codebase with a rollback plan and a changelog.", 0.2)
    assert not _term_check(doc)["passed"]
    doc["inputs"]["audience"] = "software engineers who keep one codebase, a rollback plan and a changelog"
    assert _term_check(doc)["passed"]


def test_it_replaces_defines_terms_and_has_example_stays():
    ids = {c.id for c in checks_for(genre="educational")}
    assert {"explainer.terms_explained_before_use", "explainer.has_example"} <= ids
    assert "explainer.defines_terms" not in ids
