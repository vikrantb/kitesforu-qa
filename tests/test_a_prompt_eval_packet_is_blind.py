"""A judge packet carries the request and the outputs, never who or what made them, and every judge reads two orders.

Plan section 3: "The judge never sees the prompt, the arm, the model or our claim. Every packet is judged twice in a
different order." The key that unblinds the packets is written to its own file.
"""

import json
from collections import defaultdict
from pathlib import Path

import pytest
from synthetic_eval_fixtures import write_arm_manifest, write_output

from kitesforu_qa.prompt_eval.fixtures import FixtureError, open_arm, require_private
from kitesforu_qa.prompt_eval.packets import BlindingError, build_run, output_labels, write_run
from kitesforu_qa.prompt_eval.rows import load_rows, select_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
ROW_IDS = ["short-ai-next-word", "long-debate"]
ARM_SENTINEL = "armsentinelzq"
MODEL_SENTINEL = "model-sentinel-qx9"
PROMPT_SENTINEL = "PROMPT SENTINEL 7731 never shown to a judge"
SAMPLE_SENTINELS = ("s-sentinel-a", "s-sentinel-b")


def make_fixtures(root: Path) -> Path:
    fixtures = root / "fixtures"
    write_arm_manifest(fixtures, ARM_SENTINEL, model=MODEL_SENTINEL, prompt=PROMPT_SENTINEL)
    for arm in (ARM_SENTINEL, "control-arm", "third-arm"):
        for row_id in ROW_IDS:
            for sample in SAMPLE_SENTINELS:
                write_output(fixtures, arm, row_id, sample,
                             [("Host1", f"{row_id} line one from one arm"), ("Host2", "and a reply")],
                             model=MODEL_SENTINEL if arm == ARM_SENTINEL else "control-model-id",
                             prompt=PROMPT_SENTINEL, arm=arm, prompt_words=2000)
    return fixtures


def built_run(fixtures: Path, **kwargs):
    rows = select_rows(load_rows(), ROW_IDS)
    arms = [open_arm(fixtures / "arms", a) for a in (ARM_SENTINEL, "control-arm", "third-arm")]
    return build_run(rows, arms, **kwargs)


@pytest.fixture
def run_dir(tmp_path):
    fixtures = make_fixtures(tmp_path)
    run_dir = fixtures / "judging" / "r1"
    write_run(built_run(fixtures), run_dir)
    return run_dir


def test_no_arm_model_prompt_or_sample_reaches_a_packet_or_the_manifest(run_dir):
    judge_side = [p.read_text().lower() for p in sorted((run_dir / "packets").glob("*.json"))]
    judge_side.append((run_dir / "manifest.json").read_text().lower())
    assert len(judge_side) > 2, "no packets were written"
    for sentinel in (ARM_SENTINEL, MODEL_SENTINEL, PROMPT_SENTINEL, *SAMPLE_SENTINELS, "control-model-id",
                     "prompt_words"):
        assert not [t for t in judge_side if sentinel.lower() in t], f"{sentinel!r} reached a judge"
    # Positive control: the same probe finds the arm, model and samples in the key, and the prompt in its source.
    key_text = (run_dir / "key.json").read_text().lower()
    for sentinel in (ARM_SENTINEL, MODEL_SENTINEL, *SAMPLE_SENTINELS):
        assert sentinel.lower() in key_text, f"probe control: {sentinel!r} missing from the key"
    arm_source = (run_dir.parents[1] / "arms" / ARM_SENTINEL / "arm.json").read_text().lower()
    assert PROMPT_SENTINEL.lower() in arm_source


def test_a_packet_carries_the_request_and_every_output(run_dir):
    key = json.loads((run_dir / "key.json").read_text())
    packet_id, entry = next(iter(key["packets"].items()))
    packet = json.loads((run_dir / "packets" / f"{packet_id}.json").read_text())
    row = next(r for r in load_rows() if r.id == entry["row"])
    assert packet["request"] == {"what": f"{row.format}, {row.length.describe()}",
                                 "who_it_is_for": row.who_it_is_for, "ask": row.topic}
    assert [o["label"] for o in packet["outputs"]] == output_labels(6) == sorted(entry["labels"])
    assert all(o["script"].startswith(f"Host1: {row.id} line one") for o in packet["outputs"])
    assert packet["judge"] == {"persona": entry["persona"], "role": entry["role"]}


def test_every_judge_reads_two_orders_the_second_the_first_reversed(run_dir):
    key = json.loads((run_dir / "key.json").read_text())
    passes = defaultdict(dict)
    for packet_id, entry in key["packets"].items():
        sequence = [(entry["labels"][label]["arm"], entry["labels"][label]["sample"])
                    for label in sorted(entry["labels"], key=output_labels(26).index)]
        passes[(entry["row"], entry["persona"], entry["family"])][entry["order"]] = sequence
        assert key["packets"][entry["pair"]]["pair"] == packet_id
    assert passes, "no passes"
    for judge, orders in passes.items():
        assert set(orders) == {0, 1}, judge
        first, second = orders[0], orders[1]
        assert first != second, f"{judge}: both orders are the same"
        assert second == list(reversed(first)), judge
        positions = defaultdict(int)
        for sequence in (first, second):
            for position, output in enumerate(sequence):
                positions[output] += position
        assert set(positions.values()) == {len(first) - 1}, f"{judge}: an output is read early in both orders"


def test_each_judge_gets_its_own_shuffle(run_dir):
    key = json.loads((run_dir / "key.json").read_text())
    firsts = {tuple(v["arm"] + v["sample"] for v in e["labels"].values())
              for e in key["packets"].values() if e["order"] == 0 and e["row"] == "long-debate"}
    assert len(firsts) > 1, "every judge read the same order"


def test_every_routed_judge_in_every_family_gets_both_orders(run_dir):
    key = json.loads((run_dir / "key.json").read_text())
    rows = {r.id: r for r in load_rows()}
    expected = sum(2 * 3 * (len(rows[r].typical_judges) + len(rows[r].expert_judges)) for r in ROW_IDS)
    assert len(key["packets"]) == expected
    roles = {(e["persona"], e["role"]) for e in key["packets"].values()}
    assert ("Rosa", "verdict") in roles and ("Sofia", "defects") in roles


def test_a_writer_that_names_its_model_is_refused_and_nothing_is_written(tmp_path):
    fixtures = make_fixtures(tmp_path)
    write_output(fixtures, ARM_SENTINEL, "long-debate", SAMPLE_SENTINELS[0],
                 [("Host1", f"As {MODEL_SENTINEL.upper()}, I think so."), ("Host2", "ok")], model=MODEL_SENTINEL)
    with pytest.raises(BlindingError, match=MODEL_SENTINEL):
        built_run(fixtures)
    assert not (fixtures / "judging").exists()


def test_a_row_missing_an_arms_output_is_refused(tmp_path):
    fixtures = make_fixtures(tmp_path)
    for path in (fixtures / "arms" / "third-arm" / "long-debate").glob("*.json"):
        path.unlink()
    with pytest.raises(FixtureError, match="third-arm/long-debate"):
        built_run(fixtures)


def test_a_row_with_one_output_is_refused(tmp_path):
    fixtures = tmp_path / "fixtures"
    write_output(fixtures, "only-arm", "long-debate", "1", [("Host1", "a"), ("Host2", "b")])
    with pytest.raises(FixtureError, match="at least 2"):
        build_run(select_rows(load_rows(), ["long-debate"]), [open_arm(fixtures / "arms", "only-arm")])


def test_an_existing_run_is_never_overwritten(run_dir):
    with pytest.raises(FixtureError, match="already exists"):
        write_run(built_run(run_dir.parents[1]), run_dir)


def test_fixtures_inside_this_public_repo_are_refused():
    with pytest.raises(FixtureError, match="PUBLIC"):
        require_private(REPO_ROOT / "fixtures-by-mistake", "fixtures directory")
    with pytest.raises(FixtureError, match="PUBLIC"):
        require_private(REPO_ROOT / "eval_set", "fixtures directory")


def test_labels_run_past_z_without_repeating():
    labels = output_labels(30)
    assert labels[:2] == ["Script A", "Script B"] and labels[25:28] == ["Script Z", "Script AA", "Script AB"]
    assert len(set(labels)) == 30
