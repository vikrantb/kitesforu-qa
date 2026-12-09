"""Finds the script words a master voices letter by letter, as a speech recognizer heard them.

A voice can read a short name or an all-caps word as an initialism: "Mara." as "M-A-R-A", "ZUL PRAX" as "Z-U-L".
The pronunciation check scores those letters as insertions, under a floor when the word is short, so no finding names
them, and a listener hears a name spelled out. A run of two or more single letters the recognizer wrote, inside a
stretch where the master departs from the script, is read left to right as the script words of that stretch (or the
words beside it) it spells, longest first, so two words spelled back to back ("Z-U-L-P-R-A-X") are both found; a
letter that starts no such word is skipped. Tokens are normalised as ``number_spelling`` does (dashes to spaces).

Some words are meant to be heard as letters (``letter_readings``): one the script writes as letters ("A/B", "I/O",
"U.S."), and an all-caps token of two to five letters, which the producer's acronym pass spells before any voice
reads it ("BFS" to "B.F.S."; ``kitesforu-workers`` ``script_normalizer.transform_acronym_spell_out``, run by
``tts_dispatcher`` on every line) unless it is one the pass leaves whole (``SAID_AS_WORDS``), and one of those the
pass still spells after a determiner when a word follows ("the CAN bus", "your NO levels").
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Iterable

from kitesforu_qa.number_spelling import normalised_words

#: The producer's everyday words (``kitesforu-workers`` ``stages/audio/everyday_words.py``, copied as it is): a word in
#: capitals that is one of these is stress, so the acronym pass leaves it whole. Its abbreviations people spell are not.
_EVERYDAY_WORDS = """
about above adds after again ago ahead air alive all alone along also and angle any apart are arms ask asks
away back bad base based basic beam beat beats been begin being below bend bends best big bit black block
blood blue board body both brain break build built busy but buy cable call calls calm came can car care carry
case catch cause cell cells chain check chess city clean clear click climb clock close code cold color come
comes core cost costs could count cross cup curve cut cycle daily dance dark data dates day days dead deck
deep dense depth desk did do does doing done door doors down draft drift drop drops dry each early earn easy
edge edges eight else empty end ends error even event ever every exact exist extra eye eyes face fact fail
fall far fast fear feed feel feels fell felt few field fifty fight file final find fine fire first fit five
fix fixed flat floor flow flows focus food foot for force form forty found four frame free fresh from front
fuel full fully game gap gas gate gates gave get gets giant gills give gives glass goal goes going gold gone
good got great green grow grows guess half hand hands hard has have head hear heart heat heavy help helps her
here high him his hit hits hold holds hole holes home hot hour hours house how huge hum human idea image in
input into iron is its job jump just keep keeps kept key kind know known knows lab label lamp land lands large
last late later layer leads leaf learn least leave left lens less let lets level lies life lift lifts light
like line lines list live lives load local lock logic long look looks loop lose loss lost lot loud low lower
made magic main major make makes many mark mass match math may maybe mean means meant meet messy metal mid
might miles mind miss mix model money month more most move moved moves much must name near neat need needs
never new next night no noise non none not note now ocean off often old on once one ones only onto open opens
order other our out over own page paper part parts pass past path paths pause pay pays peace per phone pick
piece place plain plan plant play plus point post power price proof pull pulls pump pumps pure push put quick
quiet quite race ran range rate rates raw reach read reads ready real red rest rich right ring rise rises risk
road rock role room route rule rules run runs safe said sales same saw say says scale score sea see seems seen
sees self send sends sense sent set sets setup seven shape share sharp she shift ship ships short shot show
shows side sides sign since sit site sits six sixty size skin skip sky slow small solar solid solve some soon
sort sound space spark speed spend spent split spot stack stage start state stay stays steel step steps still
stone stop stops store storm story study stuff style such sugar sun sure table take takes talk tax teach team
tell tells ten term test tests text than that the their them then there these they thick thin thing think
third this those three tied time times tiny to today token told tons too took tool tools top total touch track
trade train trap treat tree trick tried true truly trust truth try turn turns two type under until use used
users uses vague value vast very video voice wait walk wall walls want wants war warm was waste watch water
wave way ways weak week weeks weird well went were what when where which while white who whole why wide wild
will wind wins with word words work works world worse worth would write wrong year years yes yet you your zero
"""
_ABBREVIATIONS_PEOPLE_SPELL = frozenset({"ACT", "ADD", "HAD", "MAP"})

#: The all-caps tokens the producer's acronym pass leaves whole, so a voice says them as words: its
#: ``DEFAULT_ACRONYMS_AS_WORDS``, its ``EMPHASIS_CAPS_WORDS`` (the everyday words above), and the five it skips by name
#: (AM, PM, OK, BC, AD). Every other all-caps token of two to five letters it spells letter by letter.
SAID_AS_WORDS = (frozenset(_EVERYDAY_WORDS.upper().split()) - _ABBREVIATIONS_PEOPLE_SPELL) | frozenset({
    "NASA", "NATO", "AIDS", "SCUBA", "RADAR", "LASER", "OPEC", "UNICEF", "UNESCO", "PIN", "ZIP", "WIFI", "MODEM",
    "STAR", "STEM", "RAM", "TIPS", "PET", "JET",
    "WHO", "WHAT", "WHEN", "WHERE", "WHY", "HOW", "WHICH",
    "ALL", "ANY", "BOTH", "EACH", "EVERY", "FEW", "LESS", "MANY", "MORE", "MOST", "MUCH", "NONE", "ONLY", "SOME",
    "VERY", "TOO", "HALF",
    "NOT", "NEVER", "YES",
    "NOW", "THEN", "SOON", "YET", "STILL", "FIRST", "LAST", "AGAIN",
    "THIS", "THAT", "THESE", "THOSE", "HERE", "THERE",
    "MUST", "WILL", "JUST", "EVEN", "SAME", "THAN", "REAL", "WHOLE",
    "AM", "PM", "OK", "BC", "AD",
})

#: The everyday words the producer's acronym pass spells all the same when a determiner comes before them and a word
#: after them, where they name a thing: "an MD or a DO here", "your NO levels", "the CAN bus" (``everyday_words``
#: ``ABBREVIATIONS_AFTER_A_DETERMINER``, ``DETERMINERS``, ``is_after_a_determiner`` and ``is_before_a_word``, copied as
#: they are). "we CAN fix it" and "it was the CAN." say the word.
_SPELLED_AFTER_A_DETERMINER = frozenset({"CAN", "DID", "DO", "NO", "RAN"})
_DETERMINERS = frozenset({"a", "an", "the", "your", "my", "his", "her", "its", "our", "their"})
_WORD_BEFORE = re.compile(r"([A-Za-z]+)\s+$")
_WORD_AFTER = re.compile(r"\s+[A-Za-z]")

#: Single letters joined by "/" or ".": "A/B", "I/O", "U.S.", "J.R.R.".
_WRITTEN_AS_LETTERS = re.compile(r"(?<![\w./])[A-Za-z](?:[./][A-Za-z])+\.?(?![\w/])")
#: The producer's acronym pattern (``script_normalizer._ACRONYM_RE``).
_ALL_CAPS = re.compile(r"\b[A-Z]{2,5}\b")


def spelled_words(turns: Iterable[str], heard: str) -> list[str]:
    """The script words in ``turns`` that ``heard`` spells out letter by letter, in the order heard."""
    ref: list[str] = []
    for text in turns:
        ref.extend(normalised_words(text))
    hyp = normalised_words(heard)
    found: list[str] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ref, hyp, autojunk=False).get_opcodes():
        if tag not in ("replace", "insert"):
            continue
        nearby = sorted({w for w in ref[max(0, i1 - 1):i2 + 1] if len(w) >= 2}, key=len, reverse=True)
        for run in _letter_runs(hyp[j1:j2]):
            found.extend(_words_spelled(run, nearby))
    return found


def letter_readings(turns: Iterable[str]) -> dict[str, str]:
    """The script words whose reading is their letters, normalised, each with how the script writes it: "letters" for
    letters joined by "/" or "." (A/B, U.S.), "caps" for an all-caps token the producer's acronym pass spells (BFS)."""
    readings: dict[str, str] = {}
    for text in turns:
        for match in _ALL_CAPS.finditer(text):
            token = match.group()
            if token not in SAID_AS_WORDS or _is_spelled_after_a_determiner(text, match):
                readings["".join(normalised_words(token))] = "caps"
        for token in _WRITTEN_AS_LETTERS.findall(text):
            readings["".join(normalised_words(token))] = "letters"
    return readings


def _is_spelled_after_a_determiner(text: str, match: re.Match[str]) -> bool:
    """Whether the producer spells this everyday all-caps word here: a determiner just before it, a word just after."""
    if match.group() not in _SPELLED_AFTER_A_DETERMINER:
        return False
    before = _WORD_BEFORE.search(text[:match.start()])
    return bool(before) and before.group(1).lower() in _DETERMINERS and bool(_WORD_AFTER.match(text, match.end()))


def _words_spelled(run: list[str], words: list[str]) -> list[str]:
    """The words (longest first at each letter) that ``run`` spells back to back, skipping a letter that starts none."""
    letters, out, at = "".join(run), [], 0
    while at < len(letters):
        word = next((w for w in words if letters.startswith(w, at)), None)
        if word:
            out.append(word)
            at += len(word)
        else:
            at += 1
    return out


def _letter_runs(words: list[str]) -> list[list[str]]:
    """Each maximal run of two or more single-letter words."""
    runs, current = [], []
    for w in words + [""]:
        if len(w) == 1 and w.isalpha():
            current.append(w)
            continue
        if len(current) >= 2:
            runs.append(current)
        current = []
    return runs
