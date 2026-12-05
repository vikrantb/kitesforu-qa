"""A full-range video is a good video; a video that holds both ranges is not."""
from __future__ import annotations

import shutil
import subprocess
from types import SimpleNamespace

import pytest

from kitesforu_qa.harness.checks import video_sync
from kitesforu_qa.harness.check import _Skip

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg/ffprobe required")

LIMITED = ["-vf", "format=yuv420p", "-color_range", "tv"]
FULL = ["-vf", "scale=out_range=full,format=yuv420p", "-color_range", "pc"]


def _piece(path, range_args, pix_fmt="yuv420p"):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1:r=30", *range_args,
         "-c:v", "libx264", "-pix_fmt", pix_fmt, str(path)], check=True)
    return path


def _joined(tmp_path, *pieces):
    listing = tmp_path / "pieces.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in pieces))
    out = tmp_path / "joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
                    str(out)], check=True)
    return out


def _art(path):
    return SimpleNamespace(video_path=str(path), video_info={"duration": 1.0, "width": 320, "height": 180},
                           has_video=True)


@pytest.mark.parametrize("range_args, probed", [(LIMITED, "yuv420p"), (FULL, "yuvj420p")], ids=["limited", "full"])
@pytest.mark.parametrize("pieces", [1, 2])
def test_one_range_passes_both_checks(tmp_path, range_args, probed, pieces):
    art = _art(_joined(tmp_path, *[_piece(tmp_path / f"{n}.mp4", range_args) for n in range(pieces)]))
    assert video_sync._video_stream(video_sync._probe_streams(art.video_path))["pix_fmt"] == probed
    assert video_sync.pix_fmt_yuv420p(art)[0]
    assert video_sync.one_color_range(art) == (True, f"color ranges in the file: {'full' if range_args is FULL else 'limited'}")


@pytest.mark.parametrize("first, second", [(LIMITED, FULL), (FULL, LIMITED)], ids=["limited-first", "full-first"])
def test_a_video_that_holds_both_ranges_fails(tmp_path, first, second):
    art = _art(_joined(tmp_path, _piece(tmp_path / "a.mp4", first), _piece(tmp_path / "b.mp4", second)))
    assert video_sync.one_color_range(art) == (False, "color ranges in the file: full, limited")


def test_a_layout_browsers_cannot_play_still_fails(tmp_path):
    passed, evidence = video_sync.pix_fmt_yuv420p(_art(_piece(tmp_path / "a.mp4", [], pix_fmt="yuv444p")))
    assert not passed and "yuv444p" in evidence


def test_a_file_that_cannot_be_read_is_skipped_not_passed(tmp_path):
    path = tmp_path / "a.mp4"
    path.write_bytes(b"not a video")
    with pytest.raises(_Skip):
        video_sync.one_color_range(_art(path))


def _cut_before_its_full_range_half(tmp_path, sound):
    joined = _joined(tmp_path, _piece(tmp_path / "a.mp4", LIMITED), _piece(tmp_path / "b.mp4", FULL))
    whole = tmp_path / "faststart.mp4"
    tone = ["-f", "lavfi", "-i", "sine=d=2", "-c:a", "aac", "-shortest"] if sound else []
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), *tone[:4], "-c:v", "copy", *tone[4:], "-movflags",
                    "+faststart", str(whole)], check=True)
    assert video_sync._color_ranges(str(whole)) == {"full", "limited"}
    data = whole.read_bytes()
    for tenths_of_a_percent in range(200, 480, 10):
        cut = tmp_path / f"cut{tenths_of_a_percent}.mp4"
        cut.write_bytes(data[: len(data) * tenths_of_a_percent // 1000])
        yield cut


@pytest.mark.parametrize("sound", [False, True], ids=["silent", "with-sound"])
def test_a_cut_off_file_is_skipped_not_passed(tmp_path, sound):
    for cut in _cut_before_its_full_range_half(tmp_path, sound):
        with pytest.raises(_Skip):
            video_sync.one_color_range(_art(cut))


def test_a_damaged_mixed_file_never_passes(tmp_path):
    joined = _joined(tmp_path, _piece(tmp_path / "a.mp4", LIMITED), _piece(tmp_path / "b.mp4", FULL))
    data = joined.read_bytes()
    start, end = data.find(b"mdat") + 4, data.find(b"moov")
    assert 0 < start < end
    for percent in range(5, 92, 2):
        at = start + (end - start) * percent // 100
        damaged = tmp_path / "damaged.mp4"
        damaged.write_bytes(data[:at] + b"\xff" * min(4000, end - at - 4) + data[min(at + 4000, end - 4):])
        try:
            passed, _evidence = video_sync.one_color_range(_art(damaged))
        except _Skip:
            continue
        assert not passed, f"damaged at {percent}% passed"


def test_a_video_that_is_not_h264_is_skipped(tmp_path):
    path = tmp_path / "a.mp4"
    made = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1:r=30", "-c:v", "libx265",
                           "-pix_fmt", "yuv420p", str(path)], capture_output=True)
    if made.returncode:
        pytest.skip("this ffmpeg has no libx265")
    with pytest.raises(_Skip, match="hevc"):
        video_sync.one_color_range(_art(path))


def test_the_range_check_is_registered():
    from kitesforu_qa.harness.check import checks_for
    assert "video_sync.one_color_range" in {c.id for c in checks_for("video_sync")}


def test_a_whole_video_named_partial_file_is_read(tmp_path):
    named = tmp_path / "partial file.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(_piece(tmp_path / "a.mp4", LIMITED)), "-c", "copy",
                    "-metadata", "title=partial file", "-metadata", "comment=Packet corrupt", str(named)], check=True)
    assert video_sync.one_color_range(_art(named)) == (True, "color ranges in the file: limited")


def test_a_cut_off_matroska_file_is_skipped_not_passed(tmp_path):
    whole = tmp_path / "whole.mkv"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(_piece(tmp_path / "a.mp4", LIMITED)), "-c", "copy", str(whole)],
                   check=True)
    assert video_sync._color_ranges(str(whole)) == {"limited"}  # CONTROL: the whole file is read
    data = whole.read_bytes()
    cut = tmp_path / "cut.mkv"
    cut.write_bytes(data[: len(data) * 6 // 10])
    with pytest.raises(_Skip):
        video_sync.one_color_range(_art(cut))
