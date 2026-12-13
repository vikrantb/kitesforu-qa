"""full_artifact_checker.sh's edge arm runs acceptance_gate's pixel invariants, never a copy of them.

Its step 9 carried a second implementation of the gate's probe C: >= 12 pixels at >= 200 in the outer 3 columns or
rows. That is the brightness rule the gate dropped because it cannot tell a clipped box from a bright full-bleed
backdrop. The arm now calls the gate. These tests run the checker's OWN step-9 code, cut from the shell script, on a
synthetic video, so what is pinned is what the checker runs. Every frame here is synthetic.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import numpy as np
import PIL.Image as PIL_Image
import PIL.ImageDraw as PIL_ImageDraw

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg/ffprobe required")

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
_CHECKER = _SCRIPTS / "full_artifact_checker.sh"
_W, _H = 540, 960


def _step9_code() -> str:
    """The python the checker feeds its step-9 heredoc: from the line that opens it to its closing ``PY``."""
    lines = _CHECKER.read_text().splitlines()
    arm = next(i for i, ln in enumerate(lines) if ln.startswith("# 9b."))
    start = max(i for i in range(arm) if lines[i].startswith("python3 - ") and lines[i].endswith("<<'PY'"))
    end = next(i for i in range(arm, len(lines)) if lines[i] == "PY")
    return "\n".join(lines[start + 1:end]) + "\n"


def _backdrop() -> PIL_Image.Image:
    """Bright, SMOOTH, full-bleed: touches every edge and is cut by none."""
    return PIL_Image.fromarray(np.tile(np.linspace(210, 255, _W), (_H, 1)).astype(np.uint8))


def _clipped_left() -> PIL_Image.Image:
    """A bright box and its text rows running off the LEFT edge."""
    im = PIL_Image.new("L", (_W, _H), 18)
    dr = PIL_ImageDraw.Draw(im)
    dr.rectangle([-60, 340, 200, 620], fill=235)
    for i in range(6):
        dr.rectangle([-50, 370 + i * 36, 170, 386 + i * 36], fill=30)
    return im


def _run_step9(tmp_path: Path, frame: PIL_Image.Image) -> str:
    """The checker's step 9 on a 9-second video of one frame, with the work dir laid out as the script leaves it."""
    w = tmp_path / "work"
    (w / "f").mkdir(parents=True)
    png = tmp_path / "frame.png"
    frame.convert("RGB").save(png)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(png), "-t", "9", "-r", "5",
                    "-pix_fmt", "yuv420p", "-crf", "8", str(w / "v.mp4")], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(w / "v.mp4"), "-vf", "fps=1/5", str(w / "f" / "f_%03d.png")],
                   check=True)
    (w / "clips.json").write_text("[]")
    p = subprocess.run([sys.executable, "-", str(w), str(_SCRIPTS)], input=_step9_code(), capture_output=True,
                       text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-800:]
    return p.stdout


def test_the_step9_code_is_found_and_holds_no_threshold_of_its_own() -> None:
    code = _step9_code()
    assert "gate._pixel_invariants(" in code and "9b." in code
    assert not re.search(r">=\s*200", code), "a brightness threshold is back in the checker"


def test_a_bright_full_bleed_backdrop_passes_as_the_gate_passes_it(tmp_path) -> None:
    """The case that separates the two rules: the copied brightness rule FAILed it, the gate does not."""
    out = _run_step9(tmp_path, _backdrop())
    assert "edge (acceptance_gate B+C)=0 issue(s) :: PASS_DETERMINISTIC" in out, out


def test_content_cut_by_the_edge_is_found_with_the_gates_own_finding(tmp_path) -> None:
    """POSITIVE CONTROL: the arm still sees a cut, and says it in the gate's words."""
    out = _run_step9(tmp_path, _clipped_left())
    assert ":: REVIEW" in out and "EDGE-CLIP" in out and "left" in out, out
