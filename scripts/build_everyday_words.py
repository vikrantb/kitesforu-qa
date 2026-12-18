"""Writes prompt_eval/everyday_words.txt from a GPT-2 tokenizer.json: the provenance of that vendored list.

Every lowercase ascii alphabetic word of 2+ letters that is ONE token with its leading space, in token-id order
(the byte-pair merges come roughly in order of frequency), split by a marker line at token id 10,000: above it the
most frequent words, the only all-caps words read as emphasis rather than an acronym (NOT and NEVER, not TCP).

Usage: python scripts/build_everyday_words.py <path to gpt2 tokenizer.json> [out path]
It reads a local file only and downloads nothing.
"""
import json
import sys
from pathlib import Path

MOST_FREQUENT_BELOW_ID = 10_000
MARKER = f"# --- token id {MOST_FREQUENT_BELOW_ID:,} and above: everyday, but not frequent enough to read as emphasis ---"
OUT = Path(__file__).resolve().parents[1] / "src" / "kitesforu_qa" / "prompt_eval" / "everyday_words.txt"


def everyday_words_by_id(vocab: dict[str, int]) -> list[tuple[int, str]]:
    return sorted((i, t[1:]) for t, i in vocab.items()
                  if t.startswith("Ġ") and len(t) >= 3 and t[1:].isascii() and t[1:].isalpha() and t[1:].islower())


def render(words: list[tuple[int, str]]) -> str:
    head = [
        "# Everyday English words: every lowercase alphabetic word of 2+ letters that is ONE token, with its leading",
        "# space, in the GPT-2 byte-pair vocabulary (OpenAI GPT-2, MIT licence), in token-id order. A word common text",
        "# uses often enough to earn its own token is known to a general listener; one that splits into pieces is rare.",
        f"# {len(words)} words. Written by scripts/build_everyday_words.py; never edit by hand to make a script pass.",
    ]
    frequent = [w for i, w in words if i < MOST_FREQUENT_BELOW_ID]
    rest = [w for i, w in words if i >= MOST_FREQUENT_BELOW_ID]
    return "\n".join(head + frequent + [MARKER] + rest) + "\n"


if __name__ == "__main__":
    vocab = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["model"]["vocab"]
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else OUT
    out.write_text(render(everyday_words_by_id(vocab)), encoding="utf-8")
    print(f"{out}: {len(everyday_words_by_id(vocab))} words")
