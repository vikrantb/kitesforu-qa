"""Every script instrument's synthetic controls hold, and `instruments` measures nothing when one does not."""

import json

from synthetic_eval_fixtures import write_brief, write_material, write_output

from kitesforu_qa.prompt_eval import cli
from kitesforu_qa.prompt_eval.copied_phrases import load_phrases
from kitesforu_qa.prompt_eval.fixtures import open_arm
from kitesforu_qa.prompt_eval.instrument_controls import CONTROLS, Control, run_controls
from kitesforu_qa.prompt_eval.instruments import measure_outputs, render_table
from kitesforu_qa.prompt_eval.rows import load_rows, select_rows


def test_every_control_holds_and_every_instrument_has_one_to_flag_and_one_to_pass():
    results = run_controls()
    assert [c.name for c, held in results if not held] == []
    assert {c.instrument for c in CONTROLS} == {"terms", "dangling", "asks", "arithmetic"}
    assert len(CONTROLS) >= 8


def test_a_control_that_raises_did_not_hold():
    def boom():
        raise RuntimeError("instrument crashed")
    assert run_controls((Control("terms", "crashes", boom),)) == [(Control("terms", "crashes", boom), False)]


def test_instruments_measure_nothing_when_a_control_fails(tmp_path, capsys, monkeypatch):
    fixtures = tmp_path / "fixtures"
    write_output(fixtures, "arm-one", "short-octopus-hearts", "1", [("Narrator", "Octopuses have three hearts.")])
    out = tmp_path / "measures.json"
    monkeypatch.setattr(cli, "run_controls", lambda: [(Control("terms", "planted failure", lambda: False), False)])
    assert cli.main(["instruments", "--fixtures", str(fixtures), "--out", str(out)]) == 1
    printed = capsys.readouterr()
    assert "FAILED terms" in printed.out and "nothing was measured" in printed.err
    assert not out.exists()


def test_the_four_script_instruments_run_on_every_output_with_the_rows_brief(tmp_path):
    fixtures = tmp_path / "fixtures"
    row_id = "long-solo-explainer"
    write_material(fixtures, row_id, research="A worked example: 2049 = 7 x 11, so the lock is weak.")
    write_brief(fixtures, row_id, audience="curious adults who use the internet every day",
                must_include=["Tell listeners to check their own router", "a 15 minute video"], end_cta=[])
    write_output(fixtures, "old-arm", row_id, "1", [
        ("Narrator", "A message travels in three steps. Step three: the router forwards it. TCP and BGP decide."),
        ("Narrator", "Secret for 30 + 10 years means you start 20 years before.")])
    write_output(fixtures, "new-arm", row_id, "1", [
        ("Narrator", "Your phone cuts the message into small pieces. That's a packet. Check your own router too.")])
    rows = select_rows(load_rows(), [row_id])
    arms = [open_arm(fixtures / "arms", "old-arm"), open_arm(fixtures / "arms", "new-arm")]
    report = measure_outputs(rows, arms, fixtures, load_phrases())
    old, new = (next(o for o in report["outputs"] if o["arm"] == a) for a in ("old-arm", "new-arm"))
    assert old["terms_before_meaning"]["terms"] == ["TCP", "BGP"] and new["terms_before_meaning"]["n"] == 0
    assert old["terms_before_meaning"]["per_minute"] == round(2 / 15, 2)
    assert len(old["dangling_references"]) == 2 and new["dangling_references"] == []
    assert (old["asks"]["said"], old["asks"]["said_of"], old["asks"]["left_to_judges"]) == (0, 1, 1)
    assert new["asks"]["said"] == 1
    assert len(old["wrong_sums"]["script"]) == 1 and new["wrong_sums"]["script"] == []
    assert old["wrong_sums"]["research"] == new["wrong_sums"]["research"] and len(old["wrong_sums"]["research"]) == 1
    assert report["by_arm"]["old-arm"]["asks_said"] == "0/1"
    table = render_table(report)
    assert "0.13/min (2)" in table and "0/1" in table


def test_a_row_without_a_brief_or_research_says_so(tmp_path):
    fixtures = tmp_path / "fixtures"
    write_output(fixtures, "arm-one", "short-octopus-hearts", "1", [("Narrator", "Octopuses have three hearts.")])
    report = measure_outputs(select_rows(load_rows(), ["short-octopus-hearts"]),
                             [open_arm(fixtures / "arms", "arm-one")], fixtures, load_phrases())
    (item,) = report["outputs"]
    assert item["asks"] == {"measured": False, "why": "no confirmed brief with must-include asks"}
    assert item["wrong_sums"]["research"] is None
    assert "no brief" in render_table(report)


def test_a_row_in_another_language_is_not_measured_by_the_script_instruments(tmp_path):
    fixtures = tmp_path / "fixtures"
    write_output(fixtures, "arm-one", "language-hindi-duo", "1", [("Host1", "मानसून कैसे बनता है?")])
    report = measure_outputs(select_rows(load_rows(), ["language-hindi-duo"]),
                             [open_arm(fixtures / "arms", "arm-one")], fixtures, load_phrases())
    (item,) = report["outputs"]
    assert item["terms_before_meaning"] == {"measured": False, "why": "English only"}
    assert item["dangling_references"] is None and item["wrong_sums"]["script"] is None
    assert report["by_arm"]["arm-one"]["outputs_not_measured_as_english"] == 1
    assert json.dumps(report)  # the report stays JSON for --out
