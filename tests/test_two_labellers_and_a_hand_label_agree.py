"""Restatement is labelled turn by turn by a labeller of each model family, beside the hand label and two controls.

``packets --role restatement`` gives every output its own packet per family, its turns numbered, plus the two
synthetic controls; ``judge`` puts the labeller's role, not a persona file, before each; ``unblind`` reports each
labeller's restating share per arm and how often every two labellers (the hand label among them) agree, with Cohen's
kappa and n. Every fixture here is synthetic and every answer is written by the test: $0, no model is called.
"""

import json
from pathlib import Path

import pytest
from synthetic_eval_fixtures import write_output

from kitesforu_qa.prompt_eval import judging
from kitesforu_qa.prompt_eval import restatement_controls as controls
from kitesforu_qa.prompt_eval.cli import main
from kitesforu_qa.prompt_eval.label_agreement import label_agreement
from kitesforu_qa.prompt_eval.restatement import LABELLER, LABELLER_ROLE

ROW = "long-debate"
OTHER_ROW = "fiction-bedtime-monologue"
ARMS = ("arm-old", "arm-new")
LINES = {
    "arm-old": [("Host1", "Tides follow the moon."), ("Host2", "The moon pulls the sea toward it."),
                ("Host1", "So again, tides follow the moon."), ("Host2", "That is the whole story.")],
    "arm-new": [("Host1", "Tides follow the moon."), ("Host2", "The moon pulls the sea toward it."),
                ("Host1", "The sun pulls too, about half as hard."), ("Host2", "When both line up, tides grow.")],
}
HAND = {
    "arm-old": [("new", [], "first statement"), ("new", [], "the mechanism"), ("restates", [1], "turn 1 again"),
                ("close", [], "sums it up")],
    "arm-new": [("new", [], "first statement"), ("new", [], "the mechanism"), ("new", [], "the sun"),
                ("new", [], "spring tides")],
}
PRICES = ["--price-in", "1.0", "--price-out", "2.0"]


def test_kappa_and_agreement_are_the_textbook_figures():
    half = label_agreement(["r", "r", "n", "n"], ["r", "n", "n", "n"])
    assert (half.n, half.agreed, half.rate, half.kappa) == (4, 3, 0.75, 0.5)
    assert label_agreement(["r", "n", "h"], ["r", "n", "h"]).kappa == 1.0
    assert label_agreement(["r", "n"], ["n", "r"]).kappa == -1.0
    assert label_agreement(["n", "n"], ["n", "n"]).kappa is None, "chance agrees on every unit: undefined"
    assert label_agreement([], []).n == 0
    with pytest.raises(ValueError):
        label_agreement(["n"], ["n", "n"])


def make_fixtures(tmp_path: Path, hand: bool = True) -> Path:
    fixtures = tmp_path / "fixtures"
    for arm in ARMS:
        write_output(fixtures, arm, ROW, "1", LINES[arm])
        if hand:
            path = fixtures / "hand_labels" / "restatement" / arm / ROW / "1.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"turns": [
                {"turn": i, "starts": LINES[arm][i - 1][1][:12], "label": label, "earlier": earlier, "why": why}
                for i, (label, earlier, why) in enumerate(HAND[arm], start=1)]}))
    return fixtures


def packets(fixtures: Path, *extra: str) -> int:
    return main(["packets", "--fixtures", str(fixtures), "--run", "r1", "--row", ROW, "--role", "restatement",
                 "--family", "openai", "--family", "google", *extra])


def read_run(fixtures: Path) -> tuple[Path, list[dict], dict]:
    run_dir = fixtures / "judging" / "r1"
    return (run_dir, json.loads((run_dir / "manifest.json").read_text()),
            json.loads((run_dir / "key.json").read_text()))


def test_each_output_and_each_control_gets_one_labeller_packet_per_family(tmp_path):
    fixtures = make_fixtures(tmp_path)
    assert packets(fixtures) == 0
    run_dir, manifest, key = read_run(fixtures)
    assert len(manifest) == (len(ARMS) + len(controls.ARMS)) * 2
    assert {(m["role"], m["persona"]) for m in manifest} == {("restatement", LABELLER)}
    labelled = sorted((e["row"], e["labels"]["Script A"]["arm"], e["family"]) for e in key["packets"].values())
    assert labelled == sorted((row, arm, family) for family in ("openai", "google")
                              for row, arm in [(ROW, a) for a in ARMS] + [(controls.ROW_ID, a) for a in controls.ARMS])
    for line in manifest:
        packet = json.loads((run_dir / line["file"]).read_text())
        entry = key["packets"][line["packet_id"]]
        (output,) = packet["outputs"]
        assert output["label"] == "Script A" and entry["pair"] is None
        assert [t["turn"] for t in output["turns"]] == list(range(1, len(entry["labels"]["Script A"]["turn_words"]) + 1))
        assert packet["judge"] == {"persona": LABELLER, "role": "restatement"}
        assert "The definition:" in packet["instructions"]
        assert entry["labels"]["Script A"]["hand"] is not None, "every output here has a hand label"
    judge_side = "".join(p.read_text() for p in (run_dir / "packets").glob("*.json")) + json.dumps(manifest)
    for secret in (*ARMS, *controls.ARMS, "turn 1 again", "sums it up", "first statement of the thesis"):
        assert secret not in judge_side, f"{secret!r} reached a labeller"
    key_text = json.dumps(key)
    assert "turn 1 again" in key_text and "first statement of the thesis" in key_text, "probe control: the key"
    assert len(key["restatement_definition_sha256"]) == 64


def test_labelling_needs_an_arms_output_somewhere_but_not_on_every_row(tmp_path):
    fixtures = make_fixtures(tmp_path)
    write_output(fixtures, "arm-elsewhere", OTHER_ROW, "1", [("Narrator", "The otter yawned.")])
    common = ["packets", "--fixtures", str(fixtures), "--row", ROW, "--row", OTHER_ROW, "--family", "openai",
              "--arm", "arm-old", "--arm", "arm-elsewhere"]
    assert main([*common, "--run", "labels", "--role", "restatement"]) == 0
    assert main([*common, "--run", "ranks", "--role", "restatement", "--role", "verdict"]) == 1, \
        "a ranking still needs every arm on every row"
    assert main(["packets", "--fixtures", str(fixtures), "--row", OTHER_ROW, "--family", "openai", "--arm",
                 "arm-old", "--run", "nothing", "--role", "restatement"]) == 1


def test_an_arm_named_like_a_control_is_refused(tmp_path, capsys):
    fixtures = make_fixtures(tmp_path)
    write_output(fixtures, controls.RESTATED_ARM, ROW, "1", [("Narrator", "x")])
    assert packets(fixtures) == 1
    assert "restatement controls' own" in capsys.readouterr().err


def test_the_labeller_is_given_its_role_not_a_persona_file(tmp_path, capsys):
    fixtures = make_fixtures(tmp_path)
    assert main(["packets", "--fixtures", str(fixtures), "--run", "r1", "--row", ROW, "--role", "restatement"]) == 0
    run_dir, manifest, _ = read_run(fixtures)
    pending = judging.pending_packets(run_dir, judging.family_lines(run_dir, "openai"))
    assert len(pending) == len(ARMS) + len(controls.ARMS)
    assert all(p.persona_text == LABELLER_ROLE and p.is_labeller for p in pending)
    capsys.readouterr()
    assert main(["judge", "--fixtures", str(fixtures), "--run", "r1", "--family", "google", "--dry-run",
                 "--model", "judge-x", *PRICES]) == 0
    assert "dry run, nothing sent: 4 call(s)" in capsys.readouterr().out
    briefs = tmp_path / "briefs"
    assert main(["judge", "--fixtures", str(fixtures), "--run", "r1", "--family", "anthropic",
                 "--emit-briefs", str(briefs)]) == 0
    for line in [m for m in manifest if m["family"] == "anthropic"]:
        brief = (briefs / f"{line['packet_id']}.md").read_text()
        assert "You are the restatement labeller this role describes" in brief and LABELLER_ROLE in brief
        assert (run_dir / line["file"]).read_text().rstrip("\n") in brief
        assert "persona file" not in brief


def answer(packet: dict, labels: list[tuple[str, list[int]]]) -> dict:
    (output,) = packet["outputs"]
    return {"packet_id": packet["packet_id"], "per_output": [{
        "label": output["label"], "thesis": "t",
        "turns": [{"turn": i, "label": label, "earlier": earlier, "why": "w"}
                  for i, (label, earlier) in enumerate(labels, start=1)]}]}


def test_a_reply_that_breaks_the_definition_is_refused_before_it_is_written(tmp_path):
    fixtures = make_fixtures(tmp_path)
    assert packets(fixtures) == 0
    run_dir, manifest, _ = read_run(fixtures)
    packet = json.loads((run_dir / manifest[0]["file"]).read_text())
    n = len(packet["outputs"][0]["turns"])
    assert judging.answer_refusal(answer(packet, [("new", [])] * n), packet) is None
    refusal = judging.answer_refusal(answer(packet, [("restates", [])] + [("new", [])] * (n - 1)), packet)
    assert refusal and "turn 1 is a first statement" in refusal
    assert "have no label" in judging.answer_refusal(answer(packet, [("new", [])] * (n - 1)), packet)


def test_unblind_reports_each_labellers_share_the_controls_and_every_pairs_agreement(tmp_path, capsys):
    fixtures = make_fixtures(tmp_path)
    assert packets(fixtures) == 0
    run_dir, manifest, key = read_run(fixtures)
    for line in manifest:
        packet = json.loads((run_dir / line["file"]).read_text())
        source = key["packets"][line["packet_id"]]["labels"]["Script A"]
        if line["family"] == "openai":   # labels exactly as the hand label does
            labels = [(t["label"], t["earlier"]) for t in source["hand"]]
        else:                            # calls every turn new
            labels = [("new", [])] * len(source["turn_words"])
        (run_dir / "answers" / f"{line['packet_id']}.json").write_text(json.dumps(answer(packet, labels)))
    capsys.readouterr()
    assert main(["unblind", "--fixtures", str(fixtures), "--run", "r1"]) == 0
    printed = capsys.readouterr().out
    report = json.loads((run_dir / "report.json").read_text())["restatement"]
    assert report["labellers"] == ["google", "openai", "hand"]
    assert report["labelled"] == report["packets"] == len(manifest)

    old = report["rows"][ROW]["arm-old"]["labellers"]
    assert report["rows"][ROW]["arm-old"]["words"] == 22, "4 + 7 + 6 + 5 words"
    assert old["hand"]["restating"] == round(6 / 22, 4) and old["hand"]["close"] == round(5 / 22, 4)
    assert old["hand"] == old["openai"] and old["google"]["restating"] == 0.0
    assert report["arms"]["arm-new"]["hand"]["restating"] == 0.0

    assert report["controls"]["hand"]["separates"] and report["controls"]["openai"]["separates"]
    assert 0.35 <= report["controls"]["hand"]["restated"] <= 0.45 and report["controls"]["hand"]["all_new"] == 0
    assert report["controls"]["google"]["separates"] is False
    assert "google     restated   0.0%, all-new   0.0%: DOES NOT SEPARATE" in printed

    pooled = {tuple(a["labellers"]): a for a in report["agreement"]["pooled"]}
    assert set(pooled) == {("google", "openai"), ("google", "hand"), ("openai", "hand")}
    turns = len(LINES["arm-old"]) + len(LINES["arm-new"])
    assert pooled[("openai", "hand")]["n"] == turns and pooled[("openai", "hand")]["kappa"] == 1.0
    assert pooled[("openai", "hand")]["outputs"] == 2, "the controls are left out of the agreement"
    assert pooled[("google", "hand")]["agreed"] == 6 and pooled[("google", "hand")]["rate"] == 0.75
    assert pooled[("google", "hand")]["kappa"] == 0.0, "all-new against 6 new of 8 is chance agreement"
    assert "openai ~ hand: n=8 turns over 2 output(s), agreed 8 (1.00), kappa 1.00" in printed
    assert len(report["agreement"]["per_output"]) == 3 * 2
    assert "mean rank" not in printed, "a run with no verdicts prints no ranking section"


def test_a_run_with_verdicts_and_labels_reports_both(tmp_path, capsys):
    fixtures = make_fixtures(tmp_path, hand=False)
    assert main(["packets", "--fixtures", str(fixtures), "--run", "r1", "--row", ROW, "--family", "openai",
                 "--role", "verdict", "--role", "restatement"]) == 0
    run_dir, manifest, key = read_run(fixtures)
    for line in manifest:
        packet = json.loads((run_dir / line["file"]).read_text())
        if line["role"] == "verdict":
            labels = [o["label"] for o in packet["outputs"]]
            doc = {"packet_id": line["packet_id"], "ranking": labels,
                   "per_output": [{"label": label, "keep_listening": True} for label in labels]}
        else:
            doc = answer(packet, [("new", [])] * len(packet["outputs"][0]["turns"]))
        (run_dir / "answers" / f"{line['packet_id']}.json").write_text(json.dumps(doc))
    capsys.readouterr()
    assert main(["unblind", "--fixtures", str(fixtures), "--run", "r1"]) == 0
    printed = capsys.readouterr().out
    report = json.loads((run_dir / "report.json").read_text())
    assert list(report["rows"]) == [ROW], "the controls' row is not a ranked row"
    assert report["restatement"]["labellers"] == ["openai", "hand"], "only the controls carry a hand label here"
    assert "mean rank" in printed and "restatement:" in printed
    hand_pairs = [a for a in report["restatement"]["agreement"]["pooled"] if a["labellers"] == ["openai", "hand"]]
    assert hand_pairs[0]["n"] == 0 and "openai ~ hand: no output labelled by both" in printed
