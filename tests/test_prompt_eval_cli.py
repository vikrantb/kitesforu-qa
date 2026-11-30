"""The prompt-eval command line runs packets -> answers -> unblind, and instruments, over a private fixtures dir."""

import json
from pathlib import Path

from synthetic_eval_fixtures import write_output

from kitesforu_qa.prompt_eval.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_packets_then_unblind_end_to_end(tmp_path, capsys):
    fixtures = tmp_path / "fixtures"
    for arm in ("old-arm", "new-arm"):
        for sample in ("1", "2"):
            write_output(fixtures, arm, "fiction-bedtime-monologue", sample,
                         [("Narrator", f"The otter yawned ({arm} {sample}).")])
    assert main(["packets", "--fixtures", str(fixtures), "--run", "r1", "--row", "fiction-bedtime-monologue",
                 "--family", "openai", "--role", "verdict"]) == 0
    run_dir = fixtures / "judging" / "r1"
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert [m["persona"] for m in manifest] == ["Grace", "Grace"]
    key = json.loads((run_dir / "key.json").read_text())
    # A judge who always prefers new-arm and keeps listening only to it.
    for item in manifest:
        packet = json.loads((run_dir / item["file"]).read_text())
        labels = key["packets"][item["packet_id"]]["labels"]
        ranking = sorted((o["label"] for o in packet["outputs"]),
                         key=lambda label: labels[label]["arm"] != "new-arm")
        answer = {"packet_id": item["packet_id"], "ranking": ranking,
                  "per_output": [{"label": label, "keep_listening": labels[label]["arm"] == "new-arm"}
                                 for label in ranking]}
        (run_dir / "answers" / f"{item['packet_id']}.json").write_text(json.dumps(answer))
    capsys.readouterr()
    assert main(["unblind", "--fixtures", str(fixtures), "--run", "r1"]) == 0
    printed = capsys.readouterr().out
    report = json.loads((run_dir / "report.json").read_text())
    arms = report["rows"]["fiction-bedtime-monologue"]["arms"]
    assert arms["new-arm"]["keep_listening"] == "4/4" and arms["old-arm"]["keep_listening"] == "0/4"
    assert arms["new-arm"]["mean_rank"] < arms["old-arm"]["mean_rank"]
    assert "n=4" in printed and (run_dir / "report.txt").read_text() == printed


def test_instruments_print_a_summary_with_the_n(tmp_path, capsys):
    fixtures = tmp_path / "fixtures"
    write_output(fixtures, "arm-one", "short-octopus-hearts", "1", [("Narrator", "Here's the thing about hearts.")])
    out = tmp_path / "measures.json"
    assert main(["instruments", "--fixtures", str(fixtures), "--row", "short-octopus-hearts", "--out", str(out)]) == 0
    assert "n=1" in capsys.readouterr().out
    assert json.loads(out.read_text())["outputs"][0]["copied_phrases"]["total"] == 1


def test_fixtures_inside_the_repo_are_refused_with_a_clear_error(capsys):
    assert main(["instruments", "--fixtures", str(REPO_ROOT / "eval_set")]) == 1
    assert "PUBLIC" in capsys.readouterr().err


def test_a_run_name_that_lands_inside_the_repo_is_refused(tmp_path, capsys):
    fixtures = tmp_path / "fixtures"
    for arm in ("old-arm", "new-arm"):
        write_output(fixtures, arm, "fiction-bedtime-monologue", "1", [("Narrator", f"The otter yawned ({arm}).")])
    escape = REPO_ROOT / "judging-by-mistake"
    assert main(["packets", "--fixtures", str(fixtures), "--run", str(escape), "--row",
                 "fiction-bedtime-monologue"]) == 1
    assert "PUBLIC" in capsys.readouterr().err
    assert not escape.exists()


def test_an_unknown_row_is_refused(tmp_path, capsys):
    (tmp_path / "fixtures" / "arms" / "a").mkdir(parents=True)
    assert main(["instruments", "--fixtures", str(tmp_path / "fixtures"), "--row", "no-such-row"]) == 1
    assert "unknown row ids" in capsys.readouterr().err


def test_an_arm_family_or_role_named_twice_is_judged_once(tmp_path):
    fixtures = tmp_path / "fixtures"
    for arm in ("old-arm", "new-arm"):
        write_output(fixtures, arm, "fiction-bedtime-monologue", "1", [("Narrator", f"The otter yawned ({arm}).")])
    assert main(["packets", "--fixtures", str(fixtures), "--run", "r1", "--row", "fiction-bedtime-monologue",
                 "--arm", "old-arm", "--arm", "old-arm", "--arm", "new-arm",
                 "--family", "openai", "--family", "openai", "--role", "verdict", "--role", "verdict"]) == 0
    run_dir = fixtures / "judging" / "r1"
    key = json.loads((run_dir / "key.json").read_text())
    assert key["packets"]
    for packet in key["packets"].values():
        assert sorted(label["arm"] for label in packet["labels"].values()) == ["new-arm", "old-arm"]
    assert {(p["family"], p["role"]) for p in key["packets"].values()} == {("openai", "verdict")}
    assert key["families"] == ["openai"] and key["roles"] == ["verdict"]
    judged = [(p["family"], p["role"], p["order"]) for p in key["packets"].values()]
    assert len(judged) == len(set(judged)) == 2, "a family or role named twice was judged twice"


def test_a_phrase_file_that_cannot_be_read_is_an_error_line_not_a_traceback(tmp_path, capsys):
    fixtures = tmp_path / "fixtures"
    write_output(fixtures, "old-arm", "short-octopus-hearts", "1", [("Narrator", "Octopuses have three hearts.")])
    phrases = tmp_path / "phrases.yaml"
    phrases.write_text("phrases:\n  - {pattern: '(unclosed', source: s}\n")
    assert main(["instruments", "--fixtures", str(fixtures), "--row", "short-octopus-hearts",
                 "--phrases", str(phrases)]) == 1
    assert capsys.readouterr().err.startswith("error: ")


def _instruments(fixtures, *extra):
    return main(["instruments", "--fixtures", str(fixtures), "--row", "short-octopus-hearts", *extra])


def test_every_file_the_instruments_read_is_an_error_line_not_a_traceback(tmp_path, capsys):
    """A rows file that is not YAML or is a directory, a phrases path that is a directory or not UTF-8, and a row's
    material file that is not UTF-8 each end in one `error:` line and exit 1."""
    fixtures = tmp_path / "fixtures"
    write_output(fixtures, "old-arm", "short-octopus-hearts", "1", [("Narrator", "Octopuses have three hearts.")])
    bad_yaml = tmp_path / "rows.yaml"
    bad_yaml.write_text("rows: [")
    not_utf8 = tmp_path / "phrases.yaml"
    not_utf8.write_bytes(b"phrases:\n  - {text: caf\xe9, source: s}\n")
    cases = [("--rows-file", str(bad_yaml)), ("--rows-file", str(tmp_path)), ("--phrases", str(tmp_path)),
             ("--phrases", str(not_utf8))]
    for flag, value in cases:
        capsys.readouterr()
        assert _instruments(fixtures, flag, value) == 1, (flag, value)
        err = capsys.readouterr().err
        assert err.startswith("error: ") and "Traceback" not in err, (flag, value, err)
    material = fixtures / "rows" / "short-octopus-hearts"
    material.mkdir(parents=True, exist_ok=True)
    from kitesforu_qa.prompt_eval.fixtures import MATERIAL_FILES
    (material / MATERIAL_FILES[0]).write_bytes(b"\xff\xfe not utf-8")
    capsys.readouterr()
    assert _instruments(fixtures) == 1
    assert capsys.readouterr().err.startswith("error: ")


def test_an_arm_output_or_manifest_that_is_not_utf8_is_an_error_line_not_a_traceback(tmp_path, capsys):
    """Every arm file the instruments read as JSON: a sample output and the arm's manifest, holding a byte that is not
    UTF-8, end in one `error:` line and exit 1, as one that is not JSON does."""
    fixtures = tmp_path / "fixtures"
    output = write_output(fixtures, "old-arm", "short-octopus-hearts", "1", [("Narrator", "Octopuses have three hearts.")])
    output.write_bytes(b'{"dialogue": [{"speaker": "Narrator", "text": "caf\xe9"}]}')
    capsys.readouterr()
    assert _instruments(fixtures) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "Traceback" not in err, err
    write_output(fixtures, "old-arm", "short-octopus-hearts", "1", [("Narrator", "Octopuses have three hearts.")])
    (fixtures / "arms" / "old-arm" / "arm.json").write_bytes(b'{"models": ["caf\xe9"]}')
    capsys.readouterr()
    assert _instruments(fixtures) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "Traceback" not in err, err


def test_a_judging_key_or_answer_that_cannot_be_read_is_an_error_line(tmp_path, capsys):
    fixtures = tmp_path / "fixtures"
    for arm in ("old-arm", "new-arm"):
        write_output(fixtures, arm, "fiction-bedtime-monologue", "1", [("Narrator", f"The otter yawned ({arm}).")])
    assert main(["packets", "--fixtures", str(fixtures), "--run", "r1", "--row", "fiction-bedtime-monologue",
                 "--family", "openai", "--role", "verdict"]) == 0
    run_dir = fixtures / "judging" / "r1"
    (run_dir / "answers" / "x.json").write_bytes(b"\xff not utf-8")
    capsys.readouterr()
    assert main(["unblind", "--fixtures", str(fixtures), "--run", "r1"]) == 1
    assert capsys.readouterr().err.startswith("error: x.json: not a readable file")
    (run_dir / "answers" / "x.json").unlink()
    (run_dir / "key.json").write_text("{not json")
    assert main(["unblind", "--fixtures", str(fixtures), "--run", "r1"]) == 1
    assert "not a readable judging key" in capsys.readouterr().err
