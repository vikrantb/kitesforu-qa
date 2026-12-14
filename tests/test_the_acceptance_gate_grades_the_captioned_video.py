"""The acceptance gate grades the captioned MP4 a creator posts, not only the video the player streams.

The gate fetched ``visual.video_url or visual.video_burned_url``: the uncaptioned render the Studio player plays.
Creators download and post the captioned MP4 (the frontend's export reads ``visual.video_burned_url``; a born-short's
shareable clip is ``outputs.clips[0].clip_url``), so a defect that lives only in the captioned file (an uncaptioned
final line, a caption over a card's label, two caption layers) passed the gate on every job it was found on.

These pins run the real ``run_gate`` on synthetic docs and synthetic videos (ffmpeg ``lavfi``). This repository is
public, so no job, user or content here is real. The defective video holds a caption bar on the bottom edge for its
whole length, which the gate's own edge probe flags; the clean one keeps everything inside the margins.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest

_QA = Path(__file__).resolve().parents[1]
_GATE = _QA / "scripts" / "acceptance_gate.py"

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe") and shutil.which("tesseract")),
    reason="ffmpeg/ffprobe synthesize the videos; the gate reads their text with tesseract before it passes them",
)

_WATCH = "https://synthetic.invalid/visuals/synthetic/episode_video.mp4"
_BURNED = "https://synthetic.invalid/visuals/synthetic/episode_video_captioned.mp4"
_CLIP = "https://synthetic.invalid/visuals/synthetic/episode_video_captioned_clip.mp4"
_AUDIOGRAM = "https://synthetic.invalid/podcasts/synthetic/synthetic/clip_0.mp4"
_VTT = "WEBVTT\n\n1\n00:00:00.000 --> 00:00:02.000\nA synthetic caption.\n"
_SECONDS = 12  # fps=1/3 extraction: four frames, enough for the gate's run rule

#: A dark canvas with one card in the middle and, for the captioned variants, a caption bar. Gray rather than
#: white keeps the clean frames clear of the gate's letterbox rule (middle vs top/bottom band brightness).
_CANVAS = "color=c=0x303030:s={size}:d={d}"
_CARD = "drawbox=x=190:y=420:w=160:h=120:color=0xb0b0b0:t=fill"
_LANDSCAPE_CARD = "drawbox=x=400:y=210:w=160:h=120:color=0xb0b0b0:t=fill"
_CAPTION_INSET = "drawbox=x=120:y=800:w=300:h=24:color=0xb0b0b0:t=fill"
_CAPTION_ON_EDGE = "drawbox=x=60:y=940:w=420:h=20:color=0xb0b0b0:t=fill"


def _video(path: Path, *filters: str, size: str = "540x960") -> Path:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", _CANVAS.format(size=size, d=_SECONDS), "-vf", ",".join(filters),
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)],
                   check=True, capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    return path


@pytest.fixture(scope="module")
def videos(tmp_path_factory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("videos")
    return {
        "clean": _video(d / "clean.mp4", _CARD),
        "captioned_clean": _video(d / "captioned_clean.mp4", _CARD, _CAPTION_INSET),
        "captioned_on_edge": _video(d / "captioned_on_edge.mp4", _CARD, _CAPTION_ON_EDGE),
        "landscape": _video(d / "landscape.mp4", _LANDSCAPE_CARD, size="960x540"),
    }


@pytest.fixture()
def gate(monkeypatch, tmp_path):
    """A fresh gate whose fetched masters land in this test's own directory."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    spec = importlib.util.spec_from_file_location("acceptance_gate_captioned", _GATE)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _doc(*, outputs: dict | None = None, **visual) -> dict:
    vis = {"status": "done", "video_status": "ready",
           "clips": [{"start_ms": 0, "duration_ms": _SECONDS * 1000, "modality": "diagram", "aspect_ratio": "9:16"}],
           **visual}
    return {"topic": "a synthetic topic", "visual": vis, "outputs": outputs or {}}


def _run(gate, monkeypatch, tmp_path, doc: dict, served: dict[str, Path]):
    """``run_gate`` on ``doc``, the fetch serving ``served`` (url -> local file). Returns (out, fetched urls)."""
    fetched: list[str] = []

    def fetch(url: str, path: str) -> bool:
        fetched.append(url)
        if url not in served:
            return False
        shutil.copyfile(served[url], path)
        return True

    monkeypatch.setattr(gate, "_fetch_job", lambda job_id: dict(doc))
    monkeypatch.setattr(gate, "_fetch_master", fetch)
    out = gate.run_gate(f"synthetic-{uuid.uuid4().hex}", frames_dir=str(tmp_path / "frames"))
    return out, fetched


def _pngs(d: Path) -> list[str]:
    return sorted(p for p in os.listdir(d) if p.endswith(".png")) if d.is_dir() else []


# ---- the defect: the captioned file was never fetched ---------------------------------------------------------

def test_the_captioned_video_is_graded_beside_the_watch_video(gate, monkeypatch, tmp_path, videos):
    """The witness's shape: a clean watch video and a captioned twin whose caption sits on the frame edge."""
    out, fetched = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH, video_burned_url=_BURNED),
                        {_WATCH: videos["clean"], _BURNED: videos["captioned_on_edge"]})
    assert fetched == [_WATCH, _BURNED], f"the gate did not fetch both surfaces: {fetched}"
    watch, captioned = out["surfaces"]["watch"], out["surfaces"]["captioned"]
    assert watch["verdict"] == "PASS_DETERMINISTIC" and watch["issues"] == [], watch
    assert captioned["verdict"] == "REVIEW", captioned
    assert captioned["source"] == "visual.video_burned_url" and captioned["url"] == _BURNED
    assert out["verdict"] == "REVIEW", "the overall verdict is not the worse of the two surfaces"
    edge = [i for i in out["issues"] if "EDGE-CLIP" in i["msg"]]
    assert edge and all(i["surface"] == "captioned" for i in out["issues"]), out["issues"]
    assert any("(bottom)" in i["msg"] for i in edge), edge
    assert out["dims"] == [540, 960] == watch["dims"] == captioned["dims"]
    assert "captioned/" in out["next"], "the adversary is not told where the captioned frames are"


def test_the_shareable_clip_is_the_captioned_video_when_no_burned_url_is_set(gate, monkeypatch, tmp_path, videos):
    """A born-short's clip promotion stamps ``source: episode_video_short`` on the clip it points at the short's
    master (workers ``stages/visuals/worker.py`` ``_maybe_promote_short_video_to_clip``)."""
    clip = {"clip_url": _CLIP, "source": "episode_video_short"}
    out, fetched = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH, outputs={"clips": [clip]}),
                        {_WATCH: videos["clean"], _CLIP: videos["captioned_on_edge"]})
    assert fetched == [_WATCH, _CLIP], fetched
    captioned = out["surfaces"]["captioned"]
    assert captioned["source"] == "outputs.clips[0].clip_url" and captioned["verdict"] == "REVIEW", captioned
    assert out["verdict"] == "REVIEW"


@pytest.mark.parametrize("watch_file,captioned_file,expect_watch,expect_captioned,expect_overall", [
    ("clean", "captioned_clean", "PASS_DETERMINISTIC", "PASS_DETERMINISTIC", "PASS_DETERMINISTIC"),  # control
    ("captioned_on_edge", "captioned_clean", "REVIEW", "PASS_DETERMINISTIC", "REVIEW"),
    (None, "captioned_clean", "FAIL", "PASS_DETERMINISTIC", "FAIL"),  # the watch video is not fetchable
    ("clean", None, "PASS_DETERMINISTIC", "FAIL", "FAIL"),  # the captioned video is not fetchable
])
def test_the_verdict_is_the_worse_of_the_two_surfaces(gate, monkeypatch, tmp_path, videos, watch_file,
                                                      captioned_file, expect_watch, expect_captioned, expect_overall):
    served = {url: videos[name] for url, name in ((_WATCH, watch_file), (_BURNED, captioned_file)) if name}
    out, fetched = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH, video_burned_url=_BURNED), served)
    assert fetched == [_WATCH, _BURNED], fetched
    surfaces = out["surfaces"]
    assert (surfaces["watch"]["verdict"], surfaces["captioned"]["verdict"], out["verdict"]) == (
        expect_watch, expect_captioned, expect_overall), out["issues"]
    for name in ("watch", "captioned"):
        assert all(i["surface"] == name for i in surfaces[name]["issues"]), surfaces[name]
    assert {i["surface"] for i in out["issues"]} <= {"watch", "captioned"}
    assert len(out["issues"]) == len(surfaces["watch"]["issues"]) + len(surfaces["captioned"]["issues"])


def test_a_video_whose_master_says_words_its_script_never_had_is_reviewed(gate, monkeypatch, tmp_path, videos):
    """Both surfaces clean (the control above passes them), and the producer's pronunciation check heard 13 words the
    script does not have: the video job is reviewed for the master, not passed on its frames."""
    doc = _doc(video_url=_WATCH, video_burned_url=_BURNED)
    doc["stages"] = {"job-audio": {"qa": {"pronunciation": {"enabled": True, "skipped": False, "insertions": 13,
                                                            "word_count_reference": 62}}}}
    out, _ = _run(gate, monkeypatch, tmp_path, doc, {_WATCH: videos["clean"], _BURNED: videos["captioned_clean"]})
    assert (out["surfaces"]["watch"]["verdict"], out["surfaces"]["captioned"]["verdict"]) == (
        "PASS_DETERMINISTIC", "PASS_DETERMINISTIC"), out["issues"]
    assert out["verdict"] == "REVIEW", out["issues"]
    spoken = [i for i in out["issues"] if i["msg"].startswith("SPOKEN, NOT WRITTEN")]
    assert [(i["sev"], i["surface"]) for i in spoken] == [("MAJOR", "job")], out["issues"]


# ---- the captioned file that should exist and does not --------------------------------------------------------

@pytest.mark.parametrize("burn,clip_url", [
    ({"video_caption_burn": "karaoke"}, None),
    ({"captions_vtt": _VTT}, None),  # a burn that failed every arm stamps nothing; the VTT says one ran
    # A born-short's clip promotion falls back to the watch render when no burn landed: uncaptioned.
    ({"captions_vtt": _VTT}, _WATCH),
])
def test_a_missing_captioned_video_is_major_when_the_caption_burn_was_on(gate, monkeypatch, tmp_path, videos,
                                                                       burn, clip_url):
    outputs = {"clips": [{"clip_url": clip_url, "source": "episode_video_short"}]} if clip_url else {}
    out, fetched = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH, outputs=outputs, **burn),
                        {_WATCH: videos["clean"]})
    assert fetched == [_WATCH], fetched
    captioned = out["surfaces"]["captioned"]
    assert captioned["verdict"] == "REVIEW" and captioned["url"] == "", captioned
    assert [i["sev"] for i in out["issues"]] == ["MAJOR"], out["issues"]
    issue = out["issues"][0]
    assert issue["surface"] == "captioned" and issue["msg"].startswith("CAPTIONED VIDEO MISSING"), issue
    assert out["verdict"] == "REVIEW" and out["surfaces"]["watch"]["verdict"] == "PASS_DETERMINISTIC"


def _lease(expires_at_ms: int, owner: str = "synthetic-pass") -> dict:
    return {"owner": owner, "expires_at_ms": expires_at_ms}


def test_a_captioned_copy_still_being_burned_is_not_yet_not_missing(gate, monkeypatch, tmp_path, videos):
    """The producer writes ``ready`` with the clean master first and burns the captioned copy after it, under the
    assembly lease it still holds. A gate run in that window said CAPTIONED VIDEO MISSING about a copy that landed
    minutes later. It now says NOT YET and until when, and stays a MAJOR: nothing has graded that file."""
    until = int(time.time() * 1000) + 600_000
    doc = _doc(video_url=_WATCH, captions_vtt=_VTT, video_assembly_lease=_lease(until))
    out, fetched = _run(gate, monkeypatch, tmp_path, doc, {_WATCH: videos["clean"]})
    assert fetched == [_WATCH], fetched
    captioned = out["surfaces"]["captioned"]
    assert captioned["verdict"] == "REVIEW" and captioned["pending_until_ms"] == until, captioned
    assert [(i["sev"], i["surface"]) for i in out["issues"]] == [("MAJOR", "captioned")], out["issues"]
    msg = out["issues"][0]["msg"]
    assert msg.startswith("CAPTIONED VIDEO NOT YET") and time.strftime("%H:%M:%SZ", time.gmtime(until / 1000)) in msg
    assert out["verdict"] == "REVIEW"


@pytest.mark.parametrize("lease", [
    _lease(1_000),  # expired long ago: the pass that held it is gone
    {"expires_at_ms": 4_102_444_800_000},  # no owner: nobody holds it (the readiness rule)
], ids=["expired", "unowned"])
def test_a_lease_nobody_holds_live_leaves_the_copy_missing(gate, monkeypatch, tmp_path, videos, lease):
    """CONTROL for NOT YET: a lease that is expired or owned by nobody is no burn in flight, so the copy is missing."""
    doc = _doc(video_url=_WATCH, captions_vtt=_VTT, video_assembly_lease=lease)
    out, _ = _run(gate, monkeypatch, tmp_path, doc, {_WATCH: videos["clean"]})
    assert [i["msg"][:23] for i in out["issues"]] == ["CAPTIONED VIDEO MISSING"], out["issues"]
    assert "pending_until_ms" not in out["surfaces"]["captioned"]


@pytest.mark.parametrize("extra", [
    {"clips_settled_at": None},  # a pass cleared the stamp and holds no lease (the stage claim fell open)
    {"clips_settled_at": None, "visuals_stage_lease": _lease(1_000)},  # the pass that cleared it died
    {"clips_settled_at": ""},
], ids=["stamp-cleared-no-lease", "stamp-cleared-lease-expired", "stamp-empty"])
def test_a_cleared_settle_stamp_with_no_live_lease_leaves_the_copy_missing(gate, monkeypatch, tmp_path, videos,
                                                                          extra):
    """NOT YET needs a live lease to say when the copy is due. A cleared settle stamp is work in flight to the wait,
    but with no live lease there is no end to report: the copy is missing, and the gate still writes its report."""
    doc = _doc(video_url=_WATCH, captions_vtt=_VTT, **extra)
    out, _ = _run(gate, monkeypatch, tmp_path, doc, {_WATCH: videos["clean"]})
    assert [i["msg"][:23] for i in out["issues"]] == ["CAPTIONED VIDEO MISSING"], out["issues"]
    assert "pending_until_ms" not in out["surfaces"]["captioned"] and out["verdict"] == "REVIEW"


def test_a_live_stage_lease_alone_is_not_yet_until_it_ends(gate, monkeypatch, tmp_path, videos):
    """A re-render over a delivered video holds the stage lease for its whole render, with no assembly lease."""
    now = int(time.time() * 1000)
    stage_until = now + 300_000
    doc = _doc(video_url=_WATCH, captions_vtt=_VTT, visuals_stage_lease=_lease(stage_until),
               video_assembly_lease=_lease(now - 1_000))
    out, _ = _run(gate, monkeypatch, tmp_path, doc, {_WATCH: videos["clean"]})
    assert out["surfaces"]["captioned"]["pending_until_ms"] == stage_until, out["surfaces"]["captioned"]
    assert out["issues"][0]["msg"].startswith("CAPTIONED VIDEO NOT YET"), out["issues"]


def test_no_captioned_video_and_no_burn_is_absent_not_a_defect(gate, monkeypatch, tmp_path, videos):
    """CONTROL for the MAJOR above: nothing on the doc says a burn ran, so there is nothing missing to report."""
    out, fetched = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH), {_WATCH: videos["clean"]})
    assert fetched == [_WATCH]
    assert out["surfaces"]["captioned"]["verdict"] == "ABSENT" and out["issues"] == [], out
    assert out["verdict"] == "PASS_DETERMINISTIC"


def _social_clip() -> dict:
    """``outputs.clips[0]`` as the social-clips writer leaves it on an episode: a scored excerpt from mid-episode,
    rendered as a vertical audiogram, with no ``source`` (workers ``stages/combined/social_clips.py``)."""
    return {"start_ms": 30000, "end_ms": 60000, "score": 0.8, "hook": "a synthetic hook",
            "caption": "a synthetic caption", "start_segment": 3, "end_segment": 6, "clip_url": _AUDIOGRAM}


@pytest.mark.parametrize("burn,expect_captioned,expect_overall", [
    ({"captions_vtt": _VTT}, "REVIEW", "REVIEW"),  # the burn ran and left no captioned MP4: that is the finding
    ({}, "ABSENT", "PASS_DETERMINISTIC"),  # nothing says a burn ran, so nothing is missing
])
def test_a_social_audiogram_is_never_graded_as_the_captioned_video(gate, monkeypatch, tmp_path, videos, burn,
                                                                   expect_captioned, expect_overall):
    """An episode's ``outputs.clips[0].clip_url`` is the social audiogram, not a captioned copy of the episode: a
    vertical excerpt that starts mid-episode. Graded as the captioned video, it read as a 16:9 episode cut into 9:16
    (a false BLOCKER), and it hid the real finding when the burn had left no captioned MP4."""
    landscape = [{"start_ms": 0, "duration_ms": _SECONDS * 1000, "modality": "diagram", "aspect_ratio": "16:9"}]
    doc = _doc(video_url=_WATCH, clips=landscape, outputs={"clips": [_social_clip()]}, **burn)
    out, fetched = _run(gate, monkeypatch, tmp_path, doc, {_WATCH: videos["landscape"], _AUDIOGRAM: videos["clean"]})
    assert fetched == [_WATCH], f"the social audiogram was fetched as the captioned video: {fetched}"
    watch, captioned = out["surfaces"]["watch"], out["surfaces"]["captioned"]
    assert watch["verdict"] == "PASS_DETERMINISTIC" and watch["dims"] == [960, 540], watch
    assert captioned["verdict"] == expect_captioned and captioned["url"] == "", captioned
    assert not any("ORIENTATION MISMATCH" in i["msg"] for i in out["issues"]), out["issues"]
    assert out["verdict"] == expect_overall, out["issues"]


# ---- one file, and re-runs ------------------------------------------------------------------------------------

def test_one_file_serving_both_surfaces_is_fetched_once(gate, monkeypatch, tmp_path, videos):
    """No ``video_url``: the player streams the captioned file, so both surfaces are that one file."""
    out, fetched = _run(gate, monkeypatch, tmp_path, _doc(video_burned_url=_BURNED),
                        {_BURNED: videos["captioned_on_edge"]})
    assert fetched == [_BURNED], fetched
    watch, captioned = out["surfaces"]["watch"], out["surfaces"]["captioned"]
    assert watch["source"] == "visual.video_burned_url" and watch["verdict"] == "REVIEW", watch
    assert captioned["same_file_as"] == "watch" and captioned["verdict"] == "REVIEW" and captioned["issues"] == []
    assert out["verdict"] == "REVIEW" and {i["surface"] for i in out["issues"]} == {"watch"}
    assert not (tmp_path / "frames" / "captioned").exists()


def test_a_rerun_never_grades_the_last_runs_frames(gate, monkeypatch, tmp_path, videos):
    """The default frames directory is fixed per job and surface. A longer master's tail frames from an earlier run
    stayed beside a shorter re-mux's and were graded as this run's."""
    from PIL import Image

    stale = tmp_path / "frames" / "captioned"
    stale.mkdir(parents=True)
    Image.new("L", (540, 960), 48).save(stale / "f_00099.png")
    out, _ = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH, video_burned_url=_BURNED),
                  {_WATCH: videos["clean"], _BURNED: videos["captioned_clean"]})
    assert "f_00099.png" not in _pngs(stale), _pngs(stale)
    assert out["surfaces"]["captioned"]["num_frames"] == len(_pngs(stale)) == out["surfaces"]["watch"]["num_frames"]
    assert out["verdict"] == "PASS_DETERMINISTIC", out["issues"]


def test_frames_dir_and_num_frames_still_mean_the_watch_videos_frames(gate, monkeypatch, tmp_path, videos):
    """The top-level ``frames_dir`` and ``num_frames`` keep the meaning they had before the captioned surface was
    graded: the watch video's frames, in that directory itself. The hero-user workflow reads every frame image there
    and reports ``num_frames`` as the gate gives it. The captioned MP4's frames sit in ``captioned/`` beside them."""
    out, _ = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH, video_burned_url=_BURNED),
                  {_WATCH: videos["clean"], _BURNED: videos["captioned_clean"]})
    frames = tmp_path / "frames"
    watch, captioned = out["surfaces"]["watch"], out["surfaces"]["captioned"]
    assert out["frames_dir"] == watch["frames_dir"] == str(frames), out
    assert out["num_frames"] == watch["num_frames"] == len(_pngs(frames)) > 0, out
    assert captioned["frames_dir"] == str(frames / "captioned"), captioned
    assert captioned["num_frames"] == len(_pngs(frames / "captioned")) > 0, captioned
    assert "captioned/" in out["next"], "the adversary is not told where the captioned frames are"


def test_an_unfetchable_watch_video_leaves_no_frames_dir(gate, monkeypatch, tmp_path, videos):
    """As before the captioned surface was graded, a watch video that cannot be fetched returns no ``frames_dir`` or
    ``num_frames``: the hero-user workflow reads that as the not-fetchable exit, whatever the captioned MP4 shows."""
    out, _ = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH, video_burned_url=_BURNED),
                  {_BURNED: videos["captioned_clean"]})
    assert out["verdict"] == "FAIL" and out["surfaces"]["watch"]["verdict"] == "FAIL", out
    assert "frames_dir" not in out and "num_frames" not in out, out
    assert out["surfaces"]["captioned"]["num_frames"] > 0, out["surfaces"]["captioned"]


def test_the_captioned_master_is_not_left_in_the_temp_dir(gate, monkeypatch, tmp_path, videos):
    """The captioned MP4 is fetched only to be probed and sampled; a batch of jobs must not leave one per job."""
    out, _ = _run(gate, monkeypatch, tmp_path, _doc(video_url=_WATCH, video_burned_url=_BURNED),
                  {_WATCH: videos["clean"], _BURNED: videos["captioned_clean"]})
    assert out["surfaces"]["captioned"]["num_frames"] > 0, out["surfaces"]["captioned"]
    assert not (tmp_path / f"ag_{out['job_id']}_captioned.mp4").exists(), os.listdir(tmp_path)


#: Second runs into the frames directory a first run filled, one per way a surface goes ungraded or unextracted.
_RERUNS = {
    "captioned_missing": ({"video_url": _WATCH, "captions_vtt": _VTT}, {_WATCH: "clean"}),
    "captioned_unfetchable": ({"video_url": _WATCH, "video_burned_url": _BURNED}, {_WATCH: "clean"}),
    "captioned_is_the_watch_file": ({"video_burned_url": _BURNED}, {_BURNED: "captioned_clean"}),
    "watch_unfetchable": ({"video_url": _WATCH, "video_burned_url": _BURNED}, {_BURNED: "captioned_clean"}),
}


@pytest.mark.parametrize("case", sorted(_RERUNS))
def test_a_rerun_leaves_no_earlier_frames_in_either_surface(gate, monkeypatch, tmp_path, videos, case):
    """``next`` sends the adversary to every frame in each surface's directory, so a surface this run did not extract
    must hold none of an earlier run's frames: they would be judged as this job's."""
    from PIL import Image

    frames = tmp_path / "frames"
    for d in (frames, frames / "captioned"):
        d.mkdir(parents=True, exist_ok=True)
        Image.new("L", (540, 960), 48).save(d / "f_00099.png")
    visual, served = _RERUNS[case]
    out, _ = _run(gate, monkeypatch, tmp_path, _doc(**visual), {url: videos[name] for url, name in served.items()})
    for d in (frames, frames / "captioned"):
        assert "f_00099.png" not in _pngs(d), f"{d} still holds the earlier run's frame: {_pngs(d)}"
    captioned = out["surfaces"]["captioned"]
    assert len(_pngs(frames / "captioned")) == int(captioned.get("num_frames") or 0), (case, captioned)
