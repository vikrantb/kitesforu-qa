"""The command line for the prompt eval harness: ``packets``, ``judge``, ``unblind`` and ``instruments``.

Every command reads the private fixtures directory (``--fixtures``, default ``~/kfu-work/evals/prompt-eval-set``)
and refuses one inside this public repo. Only ``judge`` calls a model, and only for the openai and google families
without ``--dry-run``; every other command costs $0.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from ..model_replies import ModelCallError
from .copied_phrases import DEFAULT_PHRASES_FILE, PhraseError, load_phrases
from .fixtures import DEFAULT_FIXTURES, FixtureError, arm_names, open_arm, require_private
from .hand_labels import HAND_LABELS_DIR
from .instrument_controls import render_controls, run_controls
from .instruments import measure_outputs, render_details, render_measurements, render_table
from .judge_prices import PriceError, judge_prices
from .judging import (
    API_FAMILIES,
    DEFAULT_MODELS,
    JudgingError,
    answer_packets,
    family_lines,
    pending_packets,
    render_outcome,
    render_plan,
    write_briefs,
)
from .packets import DEFAULT_ROLES, FAMILIES, ROLES, BlindingError, build_run, write_run
from .rows import DEFAULT_ROWS_FILE, RowError, load_rows, select_rows
from .unblind import AnswerError, build_report, read_answers, render_report


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES,
                        help=f"the private fixtures directory (default {DEFAULT_FIXTURES})")
    parser.add_argument("--rows-file", type=Path, default=DEFAULT_ROWS_FILE, help="the eval set's rows.yaml")


def _arms(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--arms-dir", type=Path, help="where arm outputs live (default <fixtures>/arms)")
    parser.add_argument("--arm", action="append", default=[], help="an arm to include (repeatable; default all)")
    parser.add_argument("--row", action="append", default=[], help="a row id to include (repeatable; default all)")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python -m kitesforu_qa.prompt_eval", description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)

    packets = sub.add_parser("packets", help="build blind judge packets and their key for one judging run")
    _common(packets)
    _arms(packets)
    packets.add_argument("--run", required=True, help="the judging run's name: <fixtures>/judging/<run>/")
    packets.add_argument("--family", action="append", choices=FAMILIES, default=[],
                         help="a judge model family (repeatable; default all three)")
    packets.add_argument("--role", action="append", choices=ROLES, default=[],
                         help="verdict (typical users), defects (experts) or restatement (a labeller of every "
                              "output's turns, beside the two synthetic controls) (repeatable; default verdict and "
                              "defects)")
    packets.add_argument("--seed", type=int, default=0, help="the shuffle seed")

    judge = sub.add_parser("judge", help="put a judging run's unanswered packets of one family before that "
                           "family's judge: a model call (openai, google) or an in-session brief (anthropic)")
    _common(judge)
    judge.add_argument("--run", required=True, help="the judging run's name: <fixtures>/judging/<run>/")
    judge.add_argument("--family", required=True, choices=FAMILIES, help="the judge model family to answer for")
    judge.add_argument("--model", help="the judge model's catalog id (default: "
                       + ", ".join(f"{f} {m}" for f, m in DEFAULT_MODELS.items()) + ")")
    judge.add_argument("--dry-run", action="store_true", help="print the calls and the estimate; send nothing")
    judge.add_argument("--emit-briefs", type=Path, metavar="DIR",
                       help="anthropic only: write one self-contained brief per unanswered packet here (private), "
                            "for an in-session agent")
    judge.add_argument("--workers-repo", type=Path, default=os.environ.get("KFU_WORKERS_REPO") or None,
                       help="the kitesforu-workers checkout whose origin/main prices the model (default "
                            "$KFU_WORKERS_REPO)")
    judge.add_argument("--price-in", type=float, help="input $ per 1M tokens, in place of the workers' price")
    judge.add_argument("--price-out", type=float, help="output $ per 1M tokens, in place of the workers' price")
    judge.add_argument("--parallel", type=int, default=4, help="calls in flight at once (default 4)")

    unblind = sub.add_parser("unblind", help="score a judging run's answers through its key")
    _common(unblind)
    unblind.add_argument("--run", required=True, help="the judging run's name: <fixtures>/judging/<run>/")

    instruments = sub.add_parser("instruments", help="measure every output: length, copied phrases, names, terms "
                                 "before meaning, dangling references, asks, wrong sums")
    _common(instruments)
    _arms(instruments)
    instruments.add_argument("--phrases", type=Path, default=DEFAULT_PHRASES_FILE, help="the copied-phrase list")
    instruments.add_argument("--out", type=Path, help="also write the full JSON report here (private)")
    instruments.add_argument("--details", action="store_true",
                             help="also print what each output was flagged for (private content: never paste it "
                                  "into this public repo)")
    return root


def _open_arms(fixtures: Path, args: argparse.Namespace) -> list:
    arms_dir = require_private(args.arms_dir, "arms directory") if args.arms_dir else fixtures / "arms"
    return [open_arm(arms_dir, name) for name in (_once_each(args.arm) or arm_names(arms_dir))]


def _once_each(values: list[str]) -> list[str]:
    """``values`` in the order given, each once: a repeated ``--arm`` would put one output in front of a judge twice
    under two labels and score that arm twice."""
    return list(dict.fromkeys(values))


def _judge(fixtures: Path, args: argparse.Namespace) -> int:
    run_dir = require_private(fixtures / "judging" / args.run, "judging run")
    lines = family_lines(run_dir, args.family)
    pending = pending_packets(run_dir, lines)
    if args.family not in API_FAMILIES:
        if args.emit_briefs is None:
            raise JudgingError(f"the {args.family} family is not called through an API here: pass --emit-briefs DIR "
                               f"and hand each brief to one in-session agent")
        written = write_briefs(run_dir, pending, require_private(args.emit_briefs, "briefs directory"))
        print(f"{len(lines)} {args.family} packet(s), {len(lines) - len(pending)} answered already; "
              f"{len(written)} brief(s) in {args.emit_briefs}: hand each to one agent, never the key.")
        return 0
    if args.emit_briefs is not None:
        raise JudgingError(f"--emit-briefs is for the anthropic family; {args.family} is called here")
    model = args.model or DEFAULT_MODELS[args.family]
    prices = judge_prices(model, workers_repo=args.workers_repo, price_in=args.price_in, price_out=args.price_out)
    sys.stdout.write(render_plan(args.run, args.family, model, lines, pending, prices, dry_run=args.dry_run))
    if args.dry_run:
        return 0
    asked = answer_packets(run_dir, args.family, model, pending, parallel=args.parallel)
    sys.stdout.write(render_outcome(asked, prices))
    return 0 if all(a.refusal is None for a in asked) else 1


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        fixtures = require_private(args.fixtures, "fixtures directory")
        rows = load_rows(args.rows_file)
        if args.command == "packets":
            run = build_run(select_rows(rows, args.row), _open_arms(fixtures, args),
                            families=tuple(_once_each(args.family)) or FAMILIES,
                            roles=tuple(_once_each(args.role)) or DEFAULT_ROLES,
                            seed=args.seed, hand_labels_dir=fixtures / HAND_LABELS_DIR)
            run_dir = require_private(fixtures / "judging" / args.run, "judging run")
            write_run(run, run_dir)
            print(f"{len(run.packets)} packets in {run_dir / 'packets'}; key in {run_dir / 'key.json'}; "
                  f"hand each judge one packet file, never the key.")
        elif args.command == "judge":
            return _judge(fixtures, args)
        elif args.command == "unblind":
            run_dir = require_private(fixtures / "judging" / args.run, "judging run")
            try:
                key = json.loads((run_dir / "key.json").read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise AnswerError(f"{run_dir / 'key.json'}: not a readable judging key ({exc})") from exc
            report = build_report(key, read_answers(run_dir / "answers"))
            text = render_report(report)
            (run_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
            (run_dir / "report.txt").write_text(text, encoding="utf-8")
            sys.stdout.write(text)
        else:
            controls = run_controls()
            sys.stdout.write(render_controls(controls))
            if not all(held for _, held in controls):
                print("error: an instrument's controls did not hold, so its measurements would not count; "
                      "nothing was measured", file=sys.stderr)
                return 1
            report = measure_outputs(select_rows(rows, args.row), _open_arms(fixtures, args), fixtures,
                                     load_phrases(args.phrases))
            if args.out:
                out = require_private(args.out, "instruments report")
                out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
            sys.stdout.write(render_measurements(report))
            sys.stdout.write(render_table(report))
            if args.details:
                sys.stdout.write(render_details(report))
    except (RowError, FixtureError, BlindingError, AnswerError, PhraseError, JudgingError, PriceError,
            ModelCallError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
