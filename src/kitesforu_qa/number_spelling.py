"""Counts the words a speech recognizer adds by spelling out a number that its reference writes in digits.

A script that writes "1,234" or "1.5%" is one token to the producer's pronunciation check (``stages/audio/quality/
pronunciation.py`` strips punctuation, so "1234" and "15"); a recognizer that hears "one thousand two hundred thirty
four" scores one substitution and five insertions against it. Those insertions are the script's own words said
aloud, not words the master invented. The tokens here are normalised as the producer normalises them, and the two
texts are aligned the way the producer's edit count would pair them. A differing stretch whose script side holds
digit-written tokens gives back the spelled-out number words heard there, but at most what the longest English
readings of those tokens take: number words past that (a number said three times, years nobody wrote) still count,
and no stretch gives back more than it inserted.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_NUMBER_WORDS = frozenset((
    "zero oh one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million "
    "billion trillion point percent dollar dollars cent cents first second third fourth fifth sixth seventh eighth "
    "ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth "
    "twentieth thirtieth fortieth fiftieth sixtieth seventieth eightieth ninetieth hundredth thousandth millionth"
).split())
_DASHES = re.compile(r"[—–\-]")
_NOT_A_WORD_CHARACTER = re.compile(r"[^\w\s']")
_SCALES = ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (10**3, "thousand"))
#: One part of a written token: a number (with thousands commas and a decimal part), a run of letters, or a sign.
_TOKEN_PART = re.compile(r"\d[\d,]*(?:\.\d+)?|[^\W\d_]+|[%$£€]")
_ORDINAL_SUFFIXES = frozenset({"st", "nd", "rd", "th"})
_CURRENCY_SIGNS = frozenset("$£€")


def normalised_words(text: str) -> list[str]:
    """Lowercase, dashes to spaces, punctuation but apostrophes dropped: the producer's ``_normalize_words``."""
    return [token for _, token in _written_tokens(text)]


def _written_tokens(text: str) -> list[tuple[str, str]]:
    """``(as written, as normalised)`` per token. Dropping punctuation never adds a space, so each written chunk is one
    normalised token or none."""
    chunks = _DASHES.sub(" ", text.lower()).split()
    return [(chunk, token) for chunk in chunks if (token := _NOT_A_WORD_CHARACTER.sub("", chunk))]


def _cardinal_words(n: int) -> int:
    """Words in the longest plain English reading of ``n``, a British "and" included ("one hundred and five")."""
    if n < 20:
        return 1
    if n < 100:
        return 1 if n % 10 == 0 else 2
    if n < 1000:
        rest = n % 100
        return 2 + (1 + _cardinal_words(rest) if rest else 0)
    for scale, _ in _SCALES:
        if n >= scale:
            head, rest = divmod(n, scale)
            words = _cardinal_words(head) + 1
            if rest:
                words += _cardinal_words(rest) + (1 if rest < 100 else 0)
            return words
    raise AssertionError(n)


def spoken_word_count(written: str, *, cents_said: bool = True) -> int:
    """The most words an English reading of a written token takes: "1,234" 7, "1.5%" 4, "$5" 2, "$4.99" 6, "21st" 2.
    A number is read as a cardinal or digit by digit, whichever is longer; an amount of money with two decimals also
    as "four dollars and ninety nine cents" when ``cents_said``; a sign adds its words, an ordinal suffix none."""
    parts = _TOKEN_PART.findall(written)
    is_money = any(part in _CURRENCY_SIGNS for part in parts)
    words = 0
    for part in parts:
        if part[0].isdecimal():
            whole, _, decimals = part.partition(".")
            digits = whole.replace(",", "")
            whole_words = len(digits) if len(digits) > 15 else max(_cardinal_words(int(digits)), len(digits))
            point_reading = 1 + len(decimals) if decimals else 0
            has_cents = cents_said and is_money and len(decimals) == 2
            cents_reading = 1 + _cardinal_words(int(decimals)) + 1 if has_cents else 0
            words += whole_words + max(point_reading, cents_reading)  # "and ninety nine cents"
        elif part in "%$£€":
            words += 1                                   # "percent", "dollars", as the recognizer writes them
        elif part not in _ORDINAL_SUFFIXES:
            words += 1                                   # a unit written beside the number
    return words


def _number_word_runs(words: list[str]) -> list[int]:
    """The lengths of the runs of number words in ``words``, an "and" joining a run only between two of them."""
    runs: list[int] = []
    current = 0
    for i, word in enumerate(words):
        joins = word == "and" and 0 < i < len(words) - 1 and words[i - 1] in _NUMBER_WORDS \
            and words[i + 1] in _NUMBER_WORDS
        if word in _NUMBER_WORDS or joins:
            current += 1
        elif current:
            runs.append(current)
            current = 0
    if current:
        runs.append(current)
    return runs


def spelled_number_insertions(reference: str, heard: str) -> int:
    """The insertions in ``heard`` against ``reference`` that are a digit-written number spelled out in words."""
    written = _written_tokens(reference)
    ref, hyp = [token for _, token in written], normalised_words(heard)
    extra = 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ref, hyp, autojunk=False).get_opcodes():
        if tag != "replace":
            continue
        numbers = [chunk for chunk, token in written[i1:i2] if _has_digit(token)]
        if not numbers:
            continue
        # The longer dollars-and-cents reading is the script's own words only for a price whose "cents" was heard;
        # without it the extra word is a stray one (a price said twice in short form, a word after the price) and
        # stays counted. Each "cents" heard lends that reading to one price, the one it lengthens most.
        cents_heard = sum(word in ("cent", "cents") for word in hyp[j1:j2])
        shortest = [spoken_word_count(number, cents_said=False) for number in numbers]
        lengthened = sorted((spoken_word_count(number) - words for number, words in zip(numbers, shortest)), reverse=True)
        allowed = sum(shortest) + sum(lengthened[:cents_heard])
        spelled = min(sum(_number_word_runs(hyp[j1:j2])), allowed)
        extra += max(0, min(spelled - len(numbers), (j2 - j1) - (i2 - i1)))
    return extra


def _has_digit(token: str) -> bool:
    return any(ch.isdecimal() for ch in token)
