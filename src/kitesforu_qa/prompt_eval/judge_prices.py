"""The $ per 1M tokens a judge model is billed, read from the kitesforu-workers checkout that owns the prices.

Input is the model's ``config/model_catalog.csv`` row (``cost_per_unit`` priced ``per 1M input tokens``). The catalog
keeps output prices only in a notes column, so output is the workers' own output table,
``_LLM_OUTPUT_PER_MILLION`` in ``src/workers/common/pricing.py``, read as a literal, never imported. Both come from
the checkout's ``origin/main``, the producer that serves, and each price names its file and commit. ``--price-in`` /
``--price-out`` replace either. A model neither source prices is refused: an estimate never prices an unknown at $0.
"""
from __future__ import annotations

import ast
import csv
import io
import subprocess
from dataclasses import dataclass
from pathlib import Path

CATALOG = "config/model_catalog.csv"
PRICING = "src/workers/common/pricing.py"
OUTPUT_TABLE = "_LLM_OUTPUT_PER_MILLION"
INPUT_UNIT = "per 1M input tokens"


class PriceError(ValueError):
    """A judge model this tool cannot price."""


@dataclass(frozen=True)
class Price:
    usd_per_million: float
    source: str


@dataclass(frozen=True)
class JudgePrices:
    model: str
    input: Price
    output: Price

    def usd(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.input.usd_per_million + tokens_out * self.output.usd_per_million) / 1_000_000


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise PriceError(f"git {' '.join(args)} in {repo} failed: {done.stderr.strip()[:200]}")
    return done.stdout


def catalog_input_price(catalog_text: str, model: str, where: str) -> Price | None:
    for row in csv.DictReader(io.StringIO(catalog_text)):
        if (row.get("model_id") or "").strip() != model:
            continue
        if (row.get("unit_description") or "").strip().lower() != INPUT_UNIT.lower():
            continue
        try:
            usd = float(row.get("cost_per_unit") or "")
        except ValueError:
            return None
        verified = (row.get("price_verified") or "").strip() or "unset"
        url = (row.get("price_source_url") or "").strip() or "no source url"
        return Price(usd, f"{where} (row enabled={(row.get('enabled') or '').strip()}, eol_date="
                          f"{(row.get('eol_date') or '').strip() or 'none'}, price_verified {verified}, {url})")
    return None


def pricing_output_price(pricing_source: str, model: str, where: str) -> Price | None:
    for node in ast.walk(ast.parse(pricing_source)):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        else:
            continue
        if isinstance(target, ast.Name) and target.id == OUTPUT_TABLE and node.value is not None:
            table = ast.literal_eval(node.value)
            usd = table.get(model) if isinstance(table, dict) else None
            return None if usd is None else Price(float(usd), f"{where} {OUTPUT_TABLE}")
    return None


def judge_prices(model: str, *, workers_repo: Path | None, price_in: float | None = None,
                 price_out: float | None = None) -> JudgePrices:
    """``model``'s input and output price: each override when given, else the workers checkout's ``origin/main``."""
    found_in = Price(price_in, "--price-in") if price_in is not None else None
    found_out = Price(price_out, "--price-out") if price_out is not None else None
    if found_in is None or found_out is None:
        if workers_repo is None:
            raise PriceError(f"no price for {model}: pass --workers-repo (or set KFU_WORKERS_REPO) to read the "
                             f"workers' prices, or --price-in and --price-out")
        sha = _git(workers_repo, "rev-parse", "--verify", "origin/main^{commit}").strip()
        if found_in is None:
            found_in = catalog_input_price(_git(workers_repo, "show", f"{sha}:{CATALOG}"), model,
                                           f"kitesforu-workers {CATALOG} @ {sha[:12]}")
        if found_out is None:
            found_out = pricing_output_price(_git(workers_repo, "show", f"{sha}:{PRICING}"), model,
                                             f"kitesforu-workers {PRICING} @ {sha[:12]}")
        missing = [flag for flag, price in (("--price-in", found_in), ("--price-out", found_out)) if price is None]
        if missing:
            raise PriceError(f"kitesforu-workers origin/main {sha[:12]} does not price {model}: pass "
                             f"{' and '.join(missing)}")
    return JudgePrices(model=model, input=found_in, output=found_out)
