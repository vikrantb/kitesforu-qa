"""The prompt eval set's harness: blind judge packets, their judges, their unblinding, and deterministic instruments.

The rows are ``eval_set/rows.yaml``. Frozen inputs and arm outputs live in a private fixtures directory, never in
this public repo (``eval_set/README.md``). Only ``judge`` spends: one model call per unanswered packet of the
openai or google family.
Run it as ``python -m kitesforu_qa.prompt_eval {packets,judge,unblind,instruments}``.
"""
