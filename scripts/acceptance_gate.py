#!/usr/bin/env python3
"""Acceptance Gate — "Open It Like the Founder" (founder escalation 2026-07-10).

The forcing function for `.claude/rules/acceptance-gate.md`: no user-facing "done" until the REAL
produced artifact is OBSERVED and an independent skeptic fails to refute "ship-ready". This module
is the deterministic + frame-extraction core (PRODUCE → PROBE → OBSERVE); the ADVERSARY step is a
fresh-context vision agent run on the emitted frames + manifest.

Proven: on the real broken job 85ec6fc9 (topic "systematic discrimination", rendered 1080x1920 with
16:9-authored clips) this FAILS on exactly the two defects the founder caught in 30s.

A delivered video is graded on BOTH surfaces a viewer can open, each with the same deterministic probes and its
own frames: the watch video the player streams (frames in ``frames_dir`` itself, as before), and the captioned MP4 a
creator downloads and posts (frames in ``<frames_dir>/captioned``): ``visual.video_burned_url``, else a born-short's
promoted clip (``outputs.clips[0]`` stamped ``source: episode_video_short``). ``surfaces``
reports each one's verdict, every issue names its ``surface``, and the verdict is the worse of the two. A job whose
caption burn was on and that carries no captioned MP4 is a MAJOR.

A job that asked for no visuals (the producer's opted-out reason) is graded as the AUDIO its listener opens, and says
``audio_only: true``: it is never failed for a video it never asked for. Every other job with no video is NOT
SURFACED, a job the producer will never re-render included: it stamps those reasons on jobs that asked for a video too.

Usage:
  python acceptance_gate.py --job-id <id> [--frames-dir DIR]
Exit 0 = deterministic PASS (still run the vision/adversary step, or the listening one for an audio-only job);
1 = deterministic FAIL; 2 = the id names no single job (NOT_FOUND / AMBIGUOUS_ID), so nothing was graded.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, NamedTuple

# The package's ONE readiness rule (stdlib only): this tree's `src`, never an installed copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from kitesforu_qa.visual_readiness import (  # noqa: E402
    PHASE_NO_VIDEO,
    PHASE_READY,
    VisualReadiness,
    is_delivered_hero_clip,
)

_EDU_KEYS = ("explain", "educat", "understand", "how ", "what is", "concept",
            "informational", "tutorial", "guide", "why do", "why does")


class JobNotResolved(LookupError):
    """The id names no single ``podcast_jobs`` document: a LOOKUP failure, never a verdict on content.

    A missing doc used to come back as ``{}`` and grade as "NOT SURFACED: visual.video_url empty", a BLOCKER
    naming the producer, for a job whose artifact was fine (a truncated 8-character id, 2026-09-06). "The job
    was not found" and "the producer never surfaced a video" are opposite diagnoses with opposite fixes."""

    def __init__(self, job_id: str, candidates: list[str]) -> None:
        self.job_id = job_id
        self.candidates = candidates
        super().__init__(f"{job_id!r} matches {len(candidates)} podcast_jobs document(s)")


def _fetch_job(job_id: str) -> dict[str, Any]:
    """The job's doc, with ``job_id`` stamped. An exact id wins; otherwise the id is read as a PREFIX (jobs are
    quoted by their first 8 characters) and must match exactly one doc. Raises ``JobNotResolved`` otherwise."""
    from google.cloud import firestore  # lazy: keeps the CLI importable without creds
    db = firestore.Client(project=os.environ.get("GCP_PROJECT", "kitesforu-dev"))
    jobs = db.collection("podcast_jobs")
    if not job_id.strip():
        raise JobNotResolved(job_id, [])
    snap = jobs.document(job_id).get()
    if snap.exists:
        doc = snap.to_dict() or {}
        doc.setdefault("job_id", job_id)
        return doc
    hits = [s.id for s in jobs.where(filter=firestore.FieldFilter("__name__", ">=", jobs.document(job_id)))
            .where(filter=firestore.FieldFilter("__name__", "<", jobs.document(job_id + "\uf8ff")))
            .limit(4).select([]).stream()]  # a 4th hit only says "more than 3"
    if len(hits) != 1:
        raise JobNotResolved(job_id, hits)
    doc = jobs.document(hits[0]).get().to_dict() or {}
    doc["job_id"] = hits[0]
    return doc


def _fetch_master(url: str, path: str) -> bool:
    """Download the surfaced master to ``path``. True only when THIS fetch exited 0 and left a non-empty file there.

    A previous run's file is removed first. The path is fixed per job, and ``curl -f`` leaves an existing file
    in place when the server answers with an error (measured: a 404 exits 56 and the old bytes stay). A failed
    re-fetch then graded the last run's master as this run's artifact. A transfer that dies part-way exits non-zero
    too (curl 18) and leaves a partial file, and an MP3 master's header still states the full duration, so what a
    failed fetch leaves is removed and never graded."""
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)
    fetch = subprocess.run(["gsutil", "-q", "cp", url, path] if url.startswith("gs://")
                           else ["curl", "-fsSL", "-o", path, url], check=False, stdin=subprocess.DEVNULL)
    if fetch.returncode != 0:
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)
        return False
    return os.path.exists(path) and os.path.getsize(path) > 0


def _probe_dims(path: str) -> tuple[int, int, float]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,duration", "-of", "csv=p=0", path],
        capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()
    parts = out.split(",")
    w = int(parts[0]) if len(parts) > 0 and parts[0].isdigit() else 0
    h = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    try:
        dur = float(parts[2])
    except (IndexError, ValueError):
        dur = 0.0
    return w, h, dur


def _extract_frames(mp4: str, out_dir: str) -> list[str]:
    """OBSERVE: one frame every ~3s across the FULL duration (never one hero frame). ffmpeg reads its stdin for
    keys, so it is given none: inherited, it ate the job ids a shell loop feeds the gate.

    A previous run's frames are removed first. The default directory is fixed per job and surface, and ffmpeg
    overwrites only the names it writes, so a shorter master (a re-mux) left the old master's tail frames in place
    and they were graded as this one's."""
    os.makedirs(out_dir, exist_ok=True)
    _remove_frames(out_dir)
    subprocess.run(["ffmpeg", "-y", "-i", mp4, "-vf", "fps=1/3,scale=540:-1",
                    os.path.join(out_dir, "f_%05d.png")],
                   capture_output=True, stdin=subprocess.DEVNULL)
    return _frames_in_order(out_dir)


def _remove_frames(out_dir: str) -> None:
    """Delete the frame files in ``out_dir``, if it exists, and nothing else in it."""
    if not os.path.isdir(out_dir):
        return
    for stale in _frames_in_order(out_dir):
        with contextlib.suppress(FileNotFoundError):
            os.remove(stale)


def _frames_in_order(out_dir: str) -> list[str]:
    """Frame files in TIME order. A string sort puts f_1000 before f_101 (past ~50 minutes at one
    frame per 3 s), which scrambles every timestamp after it; the frame number decides."""
    def _n(name: str) -> int:
        try:
            return int(name[2:-4])
        except ValueError:
            return 10 ** 9
    names = [f for f in os.listdir(out_dir) if f.startswith("f_") and f.endswith(".png")]
    return [os.path.join(out_dir, f) for f in sorted(names, key=_n)]


#: `_extract_frames` runs ffmpeg at `fps=1/3`: output frame i (0-based) is taken from inside the
#: video's [3i, 3i+3) s window. Named rather than inlined because the frame->clip mapping below is
#: only as correct as this constant, and the two must be changed together.
_FRAME_INTERVAL_MS = 3000


def _frame_time_ms(i: int) -> int:
    """Where frame i sits in the video: the MIDDLE of its window. ffmpeg's fps filter takes the
    frame at about 3i+1.3 s (measured by the #187 review from the luma clock), not 3i; using 3i
    mapped 33 of the 850 census frames to the wrong clip (a photo checked as a diagram)."""
    return i * _FRAME_INTERVAL_MS + _FRAME_INTERVAL_MS // 2


#: Modalities whose pixels are photographed or filmed: they bleed to every edge by design, so the
#: edge rule never inspects them. `ai_generated` (any diffusion image or Veo clip) counts too: the
#: first version exempted `scene_image` alone, and Veo footage (`video_hero`) then made 19 of the
#: 151 run frames in the census.
_FOOTAGE_MODALITIES = frozenset({"scene_image", "video_hero"})


def _is_footage(clip: dict | None) -> bool:
    """True when the clip's pixels are a picture. A picture reframed into a card slot keeps
    `modality: diagram` and `ai_generated: False`, but its `visual_register` says "photo": 11 of
    the 393 census clips are diagram/photo, and the one RUN on them (33ae4811 123-129 s, a
    full-bleed office scene) was a false positive. No real cut or margin touch in the census sits
    on a photo-register clip. "cartoon" is NOT exempt: diagram/cartoon clips exist and none was
    examined."""
    if not clip:
        return False
    return (clip.get("modality") in _FOOTAGE_MODALITIES or clip.get("ai_generated") is True
            or clip.get("visual_register") == "photo")


def _clip_at(clips: list[dict] | None, ts_ms: int) -> dict | None:
    """The clip covering ``ts_ms``, or None when unknown.

    None is returned for BOTH "no clips supplied" and "no clip covers this timestamp", and both
    mean the same thing to the caller: keep checking. Absence must never be read as permission
    to skip a check — that is how a gate silently turns itself off.

    The one timestamp a clip covers without spanning it is the TAIL: at or after the end of the
    last clip, the master holds that clip's last frame through the rest of the audio (workers
    ``video_assembler``'s tail hold: a freeze, or a slow motion tail over the same frame). So the
    tail is the last clip. A gap BETWEEN clips stays unknown.
    """
    last: tuple[int, dict] | None = None
    for c in clips or []:
        try:
            start = int(c.get("start_ms") or 0)
            dur = int(c.get("duration_ms") or 0)
        except (TypeError, ValueError):
            continue
        if dur > 0 and start <= ts_ms < start + dur:
            return c
        if dur > 0 and (last is None or start + dur > last[0]):
            last = (start + dur, c)
    return last[1] if last is not None and ts_ms >= last[0] else None


def _pixel_invariants(frames: list[str], clips: list[dict] | None = None) -> list[dict]:
    """PROBE invariants B (persistent letterbox band) + C (content clipped at frame edge),
    measured on the REAL extracted frames. Deterministic, $0 — catches the classes the vision
    layer would flag, without an LLM call. Rough heuristics, biased toward flagging.

    ── EDGE-CLIP IS SKIPPED ON PHOTO BEATS, AND ONLY ON PHOTO BEATS ──────────────────────────
    The gate runs on frames from the DELIVERED MASTER, which interleaves diagram beats with
    generated photography. The pipeline's OWN edge checker (`log_unsafe_bbox`) is called only
    from `diagram/render.py` — it never inspects a photo, because a photo legitimately bleeds to
    every edge. Running the diagram rule over photo frames made this gate flag 6 of 12 frames I
    had labelled clean by eye.

    MEASURED against a labelled set of four jobs (`visual.clips[].modality`):

        6cae642d  REAL defects   diagram 13 · scene_image  1
        c533260d  REAL defects   diagram 14 · scene_image  3
        131546af  FALSE positive scene_image 24 · diagram  1
        db02c066  FALSE positive scene_image 17 · diagram  3

    The false-positive jobs are photo-dominated and the true-defect jobs diagram-dominated. This
    is the "never ask a model to PERCEIVE what you can COMPUTE" case: the pipeline already LABELS
    every beat at authoring time, so no pixel heuristic is needed. Two were tried and neither
    separated the classes — brightness scored a smooth backdrop 61560, and a horizontal-gradient
    variant scored the clipped control 0.

    LETTERBOX is unaffected: a persistent black band is a defect on a photo too.

    `modality is None` occurs on real clips. It is treated as UNKNOWN and still checked — reading
    absence as "photo" would silently disable the gate on exactly the jobs whose records are
    incomplete.

    ── A BAND IS FLAT AND SEAMED, ON ANY SIDE; ONE FRAME OF IT IS A FINDING ──────────────────────
    `kitesforu_qa.edge_band` finds it (its docstring holds the measurement). The rule it replaced
    asked for a uniform DARK band at the top AND the bottom on half the frames, so a lighter canvas
    band along one edge for 4 s could not fire, and a dark full-frame card read as a letterbox.
    Bands on both opposite sides of half the frames keep the LETTERBOX message; a band anywhere
    else, on even one frame, is an EDGE BAND: frames are 3 s apart, so a 4 s band shows on one.

    ── A FAINT STRAIGHT EDGE CUT BY THE FRAME COUNTS, AND THE LAST FRAME NEEDS NO PARTNER ─────────
    `kitesforu_qa.faint_edge_cut` adds the frosted-glass card the 28-level step cannot see. And a
    cut on the LAST frame is a finding by itself: the run rule wants two frames to tell a
    held cut from motion, but nothing follows the last frame, and a push-in that ends an episode on
    a cropped card is held to the end.
    """
    issues: list[dict] = []
    try:
        import numpy as np
        from PIL import Image

        from kitesforu_qa.edge_band import edge_bands
        from kitesforu_qa.faint_edge_cut import faint_cut_edges
    except ImportError as exc:
        # LOUD, never an empty list. Returning no issues here made the gate say PASS_DETERMINISTIC
        # without looking at a single pixel: the 2026-10-11 frame census ran in a venv that had
        # drifted from the declared `Pillow>=10`, and all 8 "passes" were this branch.
        return [{"sev": "BLOCKER", "msg": (
            f"PIXEL INVARIANTS DID NOT RUN: {exc}. Install the declared dependencies "
            "(pip install -e . in kitesforu-qa); a gate that cannot look must not pass.")}]
    if not frames:
        # Same rule as the missing dependency: no frames means nothing was inspected, and that is
        # never a pass (the #187 review: a 403 body saved as the .mp4 extracted 0 frames and
        # the job PASSED).
        return [{"sev": "BLOCKER", "msg": "NO FRAMES INSPECTED: the extraction produced no frames"}]
    # EVERY FRAME, not a sample. The gate used to inspect 12 evenly spaced frames and flag edge-clip
    # only when a third of them clipped, so a defect lasting a few seconds could not register. A frame
    # costs milliseconds here, so there is nothing to save by sampling. On the 2026-10-11 frame census
    # this newly flags 2 of 9 episodes; the census's PASS verdicts themselves came from the missing
    # Pillow (the ImportError branch above). The ORIGINAL index stays with each path: it is the only
    # thing that maps a frame back to a time, and so to the clip that authored it.
    inspected = list(enumerate(frames))
    letterbox = edge_clip = 0
    readable = 0
    edge_checked = 0          # frames the EDGE-CLIP rule actually ran on (footage is skipped)
    edge_skipped_photo = 0
    clipped: list[tuple[int, frozenset]] = []  # (frame index, clipped edges), in order, for the RUN rule
    banded: list[tuple[int, dict[str, float]]] = []  # (frame index, {side: thickness}) for the EDGE BAND rule
    for idx, fp in inspected:
        try:
            im = np.asarray(Image.open(fp).convert("L"), dtype=float)
        except Exception:  # noqa: BLE001 — a bad frame is skipped, never fatal
            continue
        readable += 1
        # B: a flat band behind a full-width seam, on any side (see the docstring).
        bands = edge_bands(im)
        if bands:
            banded.append((idx, bands))
            if {"top", "bottom"} <= bands.keys() or {"left", "right"} <= bands.keys():
                letterbox += 1
        # C: content CUT OFF by the frame edge.
        #
        # This used to count BRIGHT pixels in the edge columns (`im[:, :3] >= 200`). Brightness
        # cannot tell a clipped box from a bright FULL-BLEED BACKDROP, and a backdrop legitimately
        # fills the margin — so the check both cried wolf and, worse, produced uninterpretable
        # numbers that made a fleet scope impossible ("13 of 40 frames carry margin pixels" says
        # nothing about clipping). Measured on a labelled control set: a smooth bright backdrop
        # scores 61560 bright pixels in the left margin and is perfectly fine.
        #
        # What actually distinguishes them is VERTICAL STRUCTURE. A backdrop — however bright,
        # however it ramps — changes smoothly, so no two vertically adjacent pixels differ much.
        # Content that is cut by the frame has hard horizontal boundaries where the box or the
        # text row starts and stops. Counting steps >28 in the vertical direction inside the
        # margin therefore reads ~0 for any backdrop and high for anything clipped.
        #
        # Validated on a 3-case labelled set (`tests/test_edge_clip_probe.py`, which regenerates
        # the fixtures deterministically):
        #     bright smooth backdrop -> 0    PASS   (brightness test said 61560: false positive)
        #     clean, content inset   -> 0    PASS
        #     box+text cut at x=0    -> 798  FLAG
        # and against the human-observed defect in job 9725a85c at t=21s -> left margin 660, while
        # its clean frames (t=8,11,14) score 0.
        #
        # NOTE the earlier horizontal-gradient attempt scored the clipped control 0 and was
        # discarded: a box that fills the whole margin is horizontally uniform inside it.
        mw = max(3, int(im.shape[1] * 0.03))
        mh = max(3, int(im.shape[0] * 0.03))
        def _vsteps(strip):
            return int((np.abs(np.diff(strip, axis=0)) > 28).sum())
        def _hsteps(strip):
            return int((np.abs(np.diff(strip, axis=1)) > 28).sum())
        # Footage (a photo, an illustration, Veo) legitimately bleeds to every edge: the pipeline's own
        # checker never inspects one. Skip the rule, do not merely discount it.
        if _is_footage(_clip_at(clips, _frame_time_ms(idx))):
            edge_skipped_photo += 1
        else:
            edge_checked += 1
            edges = frozenset(e for e, hit in (
                ("left", _vsteps(im[:, :mw]) >= 12), ("right", _vsteps(im[:, -mw:]) >= 12),
                ("top", _hsteps(im[:mh, :]) >= 12), ("bottom", _hsteps(im[-mh:, :]) >= 12)) if hit)
            edges |= faint_cut_edges(im)
            if edges:
                edge_clip += 1
                clipped.append((idx, edges))
    if not readable:
        return [{"sev": "BLOCKER", "msg": (
            f"NO FRAMES INSPECTED: none of the {len(frames)} extracted frame(s) could be read")}]
    if letterbox >= max(2, readable // 2):
        issues.append({"sev": "MAJOR", "msg": (
            f"LETTERBOX: {letterbox}/{readable} frames show a persistent band on two opposite edges — "
            "content not filling the frame (authored for the wrong aspect)")})
    elif banded:
        spans = ", ".join(f"{_window(i)} ({'/'.join(f'{s} {t:.0%}' for s, t in sorted(b.items()))})"
                          for i, b in banded)
        issues.append({"sev": "MAJOR", "msg": (
            f"EDGE BAND: {len(banded)}/{readable} frame(s) show a flat band behind a full-width seam at {spans}: "
            "the picture does not fill the frame there (exposed canvas, a shifted slide, or a bar)")})
    # THE DENOMINATOR IS WHAT WAS CHECKED, not what was sampled. Dividing by the full sample
    # after skipping photos would make a photo-heavy job progressively harder to flag — the gate
    # would quietly weaken on exactly the jobs where the skip applies, which is the opposite of
    # what the skip is for.
    if edge_checked and edge_clip >= max(2, edge_checked // 3):
        skipped = (f" ({edge_skipped_photo} footage frame(s) exempt — a photo, illustration or Veo "
                   "clip bleeds to the edge by design)") if edge_skipped_photo else ""
        issues.append({"sev": "MAJOR", "msg": (
            f"EDGE-CLIP: {edge_clip}/{edge_checked} checked frames have bright/text pixels hugging "
            f"the frame edge — content likely cut off-frame{skipped}")})
    # RUN rule: content at the SAME edge on 2+ CONSECUTIVE frames (3+ seconds held, not a
    # slide-in passing the edge) is a defect a viewer sees, however clean the rest of the episode
    # is. The rate rule above cannot see it on a long episode; this one names WHEN. "Same edge"
    # matters: the first version chained any edge, and alternating L/R/RB frames (a camera pan)
    # read as one long cut.
    # PRECISION, measured 2026-10-11 by reading every flagged run's frames (44 runs, 6 census
    # episodes, one adversary per episode): 27 cut content off-frame, 15 sat inside the 3% margin
    # without cutting, 2 were pictures. So the message says "cut or inside the margin", and the
    # finding is MAJOR (REVIEW, with the times for the adversary), not a BLOCKER.
    runs = _runs(clipped, min_len=2)
    if runs:
        spans = ", ".join(f"{_window(a).split('-')[0]}-{_window(b).split('-')[1]} ({'/'.join(sorted(e))})"
                          for a, b, e in runs)
        issues.append({"sev": "MAJOR", "msg": (
            f"EDGE-CLIP RUN: content held at the same frame edge on consecutive frames at {spans} "
            f"({len(runs)} run(s), {sum(b - a + 1 for a, b, _ in runs)} frame(s)): cut off-frame "
            "or inside the 3% margin")})
    # The last frame, when it clips and no run already holds it: the episode ends on it.
    last = len(frames) - 1
    if clipped and clipped[-1][0] == last and not any(a <= last <= b for a, b, _ in runs):
        issues.append({"sev": "MAJOR", "msg": (
            f"EDGE-CLIP AT THE END: the last frame ({_window(last)}) has content at the "
            f"{'/'.join(sorted(clipped[-1][1]))} edge(s), and the episode ends on it: cut off-frame or inside "
            "the 3% margin")})
    return issues


def _window(i: int) -> str:
    """Frame i's sampling window, as the issues name it: ``"72-75s"``."""
    return f"{i * _FRAME_INTERVAL_MS // 1000}-{(i + 1) * _FRAME_INTERVAL_MS // 1000}s"


def _runs(clipped: list[tuple[int, frozenset]], min_len: int = 2) -> list[tuple[int, int, frozenset]]:
    """Maximal runs of consecutive frames that keep at least one clipped edge in common, as
    (first index, last index, the shared edges), keeping runs of `min_len` frames or more."""
    runs: list[tuple[int, int, frozenset]] = []
    start = prev = None
    shared: frozenset = frozenset()
    for i, edges in clipped:
        if prev is not None and i == prev + 1 and shared & edges:
            shared = shared & edges
            prev = i
            continue
        if start is not None and prev - start + 1 >= min_len:
            runs.append((start, prev, shared))
        start = prev = i
        shared = frozenset(edges)
    if start is not None and prev - start + 1 >= min_len:
        runs.append((start, prev, shared))
    return runs


def run_gate(job_id: str, frames_dir: str | None = None, persona: str | None = None) -> dict[str, Any]:
    try:
        d = _fetch_job(job_id)
    except JobNotResolved as exc:
        if exc.candidates:
            shown = exc.candidates[:3]
            count = "more than 3" if len(exc.candidates) > 3 else str(len(exc.candidates))
            why = (f"{count} podcast_jobs documents start with {job_id!r} "
                   f"({', '.join(shown)}{', ...' if len(exc.candidates) > 3 else ''}); pass more of the id")
        else:
            why = f"no podcast_jobs document has the id {job_id!r} or starts with it"
        return {"job_id": job_id, "verdict": "AMBIGUOUS_ID" if exc.candidates else "NOT_FOUND",
                "candidates": exc.candidates[:3],
                "issues": [{"sev": "BLOCKER", "msg": f"NOT RESOLVED: {why}. A lookup failure, not a content defect."}]}
    resolved_id = str(d.get("job_id") or job_id)
    res = _grade(resolved_id, d, frames_dir, persona)
    if resolved_id != job_id:  # every verdict, early or late, says which doc a prefix resolved to
        res = {"job_id": resolved_id, "requested_id": job_id, **{k: v for k, v in res.items() if k != "job_id"}}
    return res


def _grade(job_id: str, d: dict[str, Any], frames_dir: str | None, persona: str | None) -> dict[str, Any]:
    topic = d.get("topic") or d.get("title") or ""
    vis = d.get("visual") or {}
    clips = vis.get("clips") or []
    # PRODUCE: the SURFACED url the watch page reads — never an intermediate render path. And only once the
    # ladder says it is the master the watch page shows. The api writes the URL BEFORE the status settles, so
    # a URL beside `assembling` (a re-mux after a hot-swap) is a master about to be replaced, and the frontend
    # shows "rendering", not this file (#175 round-6 design D2: the gate read the URL with no ladder check).
    url = vis.get("video_url") or vis.get("video_burned_url")
    issues: list[dict[str, str]] = []
    readiness = VisualReadiness.from_visual(vis)
    phase, why = readiness.video_phase(expected=True)
    if phase != PHASE_READY:
        # A video that is not ready may be one the job never wanted, and only the PRODUCER can say so. Its by-design
        # reasons say no video is coming, once nothing is working on the compartment at this read's clock; of them,
        # only its opted-out reason says the job never wanted one, because it stamps the others on jobs that asked for
        # a video too. Asked only here, so a ready video never reads the producer. Request fields cannot answer it:
        # `visuals_opt_out` is set on born-shorts too, and they get a video.
        producer = _producer_no_video_reasons()
        phase, why = readiness.video_phase(expected=True, no_video_reasons=producer.by_design,
                                           now_ms=int(time.time() * 1000))
        if phase == PHASE_NO_VIDEO and readiness.video_skip_reason == producer.opted_out:
            return _grade_audio(job_id, d, topic, f"{why}, by design per {producer.source}", frames_dir, persona)
        return {"job_id": job_id, "verdict": "FAIL", "topic": topic,
                "issues": [{"sev": "BLOCKER", "msg": _not_surfaced(phase, why, readiness, producer)}]}
    if not url:
        return {"job_id": job_id, "verdict": "FAIL", "topic": topic,
                "issues": [{"sev": "BLOCKER", "msg": "NOT SURFACED: visual.video_url empty"}]}

    clip_aspects = sorted({str(c.get("aspect_ratio")) for c in clips if c.get("aspect_ratio")})
    fdir = frames_dir or os.path.join(tempfile.gettempdir(), f"ag_frames_{job_id}")
    # Every surface's directory starts empty, extracted this run or not: the adversary reads every frame in each one,
    # so a surface this run does not extract (missing, the watch file itself, unfetchable) must hold none of a
    # previous run's frames.
    for surface in (WATCH, CAPTIONED):
        _remove_frames(_surface_frames_dir(fdir, surface))
    # PRODUCE + PROBE + OBSERVE every video a viewer of this job can open, each on its own: the watch video the
    # player streams and the captioned MP4 a creator downloads and posts. A defect in one is a defect in the job.
    watch_source = "visual.video_url" if vis.get("video_url") else "visual.video_burned_url"
    asked_s = _asked_seconds(d)
    watch = _grade_surface(job_id, WATCH, url, watch_source, clips, clip_aspects, fdir, asked_s)
    captioned_url, captioned_source = _captioned_video(vis, d)
    if captioned_url and captioned_url == str(url).strip():
        # One file serves both: graded once, and the captioned surface says which one it is.
        captioned = {"url": captioned_url, "source": captioned_source, "same_file_as": WATCH,
                     "verdict": watch["verdict"], "issues": []}
    elif captioned_url:
        captioned = _grade_surface(job_id, CAPTIONED, captioned_url, captioned_source, clips, clip_aspects, fdir,
                                   asked_s)
    else:
        captioned = _missing_captioned(vis, readiness, now_ms=int(time.time() * 1000))
    surfaces = {WATCH: watch, CAPTIONED: captioned}
    issues.extend(watch["issues"])
    issues.extend(captioned["issues"])

    # off-topic Veo on educational content (planner disqualifier).
    ct = str((d.get("audio_config") or {}).get("content_type") or d.get("content_type") or "").lower()
    genre = str(d.get("genre") or "").lower()
    edu = any(k in (ct + genre + topic.lower()) for k in _EDU_KEYS)
    # The producer's hero predicate (`veo_hero.is_hot_swapped`, via the package): a reclaimed STILL stamped
    # `video_hero` by degrade_ladder is not a Veo clip and must not count toward an off-topic finding.
    veo = [c for c in clips if is_delivered_hero_clip(c)]
    if edu and veo:
        # The job's clips, so every surface shows them: named as the job's, not one file's.
        issues.append({"sev": "MAJOR", "surface": "job", "msg": (
            f"OFF-TOPIC RISK: {len(veo)} abstract Veo video_hero clips on EDUCATIONAL content "
            f"('{topic[:48]}') -> prefer meaningful diagrams")})
    issues.extend(_spoken_not_written_issues(d))
    issues.extend(_spelled_word_issues(d))

    # The verdict is over every issue, so it is the worse of the two surfaces (and the job's own). `dims`,
    # `duration`, `frames_dir` and `num_frames` stay the watch video's, as they were before the captioned surface
    # was graded: the hero-user workflow reads every frame in `frames_dir` and reports `num_frames` as given, and a
    # watch video with no frames leaves both out, the not-fetchable exit it knows.
    watch_frames = ({"frames_dir": watch["frames_dir"], "num_frames": watch["num_frames"]}
                    if watch.get("frames_dir") else {})
    return {"job_id": job_id, "topic": topic, "dims": watch.get("dims"), "duration": watch.get("duration"),
            "asked_s": asked_s, "clip_aspects": clip_aspects, "verdict": _verdict(issues), "issues": issues,
            "surfaces": surfaces, **watch_frames,
            "persona": persona or None,
            "next": _adversary_brief(persona)}


#: The two videos a delivered job puts in front of people. ``watch`` is what the Studio and watch players stream
#: (``visual.video_url``, else the captioned file). ``captioned`` is the MP4 with captions burned in: the frontend's
#: export downloads it (``visual.video_burned_url``), and a born-short's shareable clip points at it
#: (``outputs.clips[0].clip_url``, stamped ``source: episode_video_short``). Creators post that file, so a caption
#: defect lives in it alone.
WATCH, CAPTIONED = "watch", "captioned"

#: The ``source`` the born-short clip promotion stamps on ``outputs.clips[0]`` when it points the shareable clip at
#: the short's own master (workers ``stages/visuals/worker.py`` ``_maybe_promote_short_video_to_clip``). The only
#: other writer of that clip is the social-clips audiogram (``stages/combined/social_clips.py``), which writes no
#: ``source``: a vertical excerpt that starts mid-episode, never a captioned copy of the video.
_PROMOTED_SHORT_CLIP_SOURCE = "episode_video_short"


def _surface_frames_dir(fdir: str, surface: str) -> str:
    """Where a surface's frames land: the watch video's in ``fdir`` itself, where every frame has always been, and the
    captioned MP4's in its own directory inside it."""
    return fdir if surface == WATCH else os.path.join(fdir, surface)


def _grade_surface(job_id: str, surface: str, url: str, source: str, clips: list[dict], clip_aspects: list[str],
                   fdir: str, asked_s: float | None = None) -> dict[str, Any]:
    """Fetch one surface's video and run every deterministic probe on it: fetchable, a video stream, its length
    against the ask (``asked_s``), the authored orientation against its own dimensions (invariant A), the pixel
    invariants on its own frames (B + C) and the text cut short on them, the frames landing in
    ``_surface_frames_dir(fdir, surface)``. Every issue carries ``surface``."""
    out: dict[str, Any] = {"url": url, "source": source}

    def done(issues: list[dict[str, str]], **found: Any) -> dict[str, Any]:
        named = [{"sev": i["sev"], "surface": surface, "msg": i["msg"]} for i in issues]
        return {**out, **found, "verdict": _verdict(named), "issues": named}

    # The watch master keeps the path it always had. The captioned one is its own file beside it, removed once it is
    # graded: nothing reads it afterwards, and a batch of jobs would otherwise leave a second master per job.
    tmp = os.path.join(tempfile.gettempdir(), f"ag_{job_id}.mp4" if surface == WATCH else f"ag_{job_id}_{surface}.mp4")
    try:
        if not _fetch_master(url, tmp):
            return done([{"sev": "BLOCKER", "msg": f"artifact not fetchable: {url}"}], num_frames=0)
        vw, vh, dur = _probe_dims(tmp)
        if not (vw and vh):
            # An error page or a truncated download saved under .mp4 has no video stream. Say so; never
            # let it reach extraction and come back as zero frames.
            return done([{"sev": "BLOCKER", "msg": f"NOT A VIDEO: the fetched artifact has no video stream ({url})"}],
                        num_frames=0)
        issues: list[dict[str, str]] = _length_issues(dur, asked_s)
        # PROBE — invariant A: authored clip orientation must match the render target.
        if vh > vw and any(a in ("16:9", "16x9", "1.78") for a in clip_aspects):
            issues.append({"sev": "BLOCKER", "msg": (
                f"ORIENTATION MISMATCH (=> CUT): video {vw}x{vh} (vertical) but clips authored "
                f"{clip_aspects} -> 16:9 visuals crop-filled into 9:16, edges CUT")})
        # OBSERVE: emit frames for the independent vision/adversary step.
        sdir = _surface_frames_dir(fdir, surface)
        frames = _extract_frames(tmp, sdir)
        issues.extend(_pixel_invariants(frames, clips))  # invariants B + C on the real frames
        issues.extend(_truncated_text_issues(frames))
        return done(issues, dims=[vw, vh], duration=dur, frames_dir=sdir, num_frames=len(frames))
    finally:
        if surface != WATCH:
            with contextlib.suppress(FileNotFoundError):
                os.remove(tmp)


#: How far a video's length may land from the ask: the founder's rule, the ask ±20%. It mirrors the producer's own
#: ``workers.common.ask_ledger.LENGTH_TOLERANCE`` (pinned in ``tests/test_qa_mirrors_match_production.py``). The
#: tolerance is shared, the measure is not: the gate reads the master's container duration (what the viewer gets),
#: the ledger the segment timeline's last end, so the two can differ by the tail.
LENGTH_TOLERANCE = 0.2


def _asked_seconds(d: dict[str, Any]) -> float | None:
    """The length the user asked for, in seconds: ``inputs.duration_min``, the field the producer's ask ledger
    reads. None when the doc carries none (an older job): the length is then not judged, and ``asked_s`` says so."""
    asked = (d.get("inputs") or {}).get("duration_min")
    if isinstance(asked, bool) or not isinstance(asked, (int, float)) or asked <= 0:
        return None
    return float(asked) * 60.0


#: Words the master says that its script does not, as the producer's pronunciation check heard them
#: (``stages["job-audio"].qa.pronunciation``). A TTS request split mid-sentence can make the model finish the sentence
#: in words nobody wrote, and no caption or fact check sees them; speech recognition adds a stray word or three to a
#: clean take. So a finding needs both a count and a share of the script.
SPOKEN_EXTRA_MIN_WORDS = 5
SPOKEN_EXTRA_MIN_SHARE = 0.04


def _spoken_not_written_issues(d: dict[str, Any]) -> list[dict[str, str]]:
    """A MAJOR when the master says words its script does not, at both floors; nothing when the check was skipped,
    switched off, or left no counts."""
    pron = (((d.get("stages") or {}).get("job-audio") or {}).get("qa") or {}).get("pronunciation")
    if not isinstance(pron, dict) or pron.get("skipped") or pron.get("enabled") is False:
        return []
    try:
        inserted, reference = int(pron.get("insertions") or 0), int(pron.get("word_count_reference") or 0)
    except (TypeError, ValueError):
        return []
    # The check counts a number the script writes in digits, heard spelled out, as insertions: the script's own words.
    spelled = _spelled_number_insertions(d, pron)
    # It also counts delivery the producer adds: a stammer on a turn's first word, a directed laugh or sigh.
    delivered = _delivery_insertions(d, pron)
    inserted -= spelled + delivered
    if reference <= 0 or inserted < SPOKEN_EXTRA_MIN_WORDS or inserted / reference < SPOKEN_EXTRA_MIN_SHARE:
        return []
    given_back = [f"{spelled} more were numbers the script writes in digits, spelled out"] if spelled else []
    if delivered:
        from kitesforu_qa.delivery_insertions import stammers_were_injected

        what = ("opening-word stammers or laughs and sighs" if stammers_were_injected(d.get("completed_at"))
                else "laughs and sighs")
        given_back.append(f"{delivered} more were {what}, as the producer injects")
    aside = f" ({'; '.join(given_back)})" if given_back else ""
    return [{"sev": "MAJOR", "surface": "job", "msg": (
        f"SPOKEN, NOT WRITTEN: the master says {inserted} words its script does not ({inserted / reference:.0%} of "
        f"{reference}){aside}, as the pronunciation check heard them; no caption shows them and no fact check "
        "read them")}]


def _spelled_word_issues(d: dict[str, Any]) -> list[dict[str, str]]:
    """A MAJOR when the master voices a script word letter by letter ("Mara" as "M-A-R-A"), as the pronunciation
    check's stored transcript heard it (``spelled_words``); nothing when the check was skipped or left no transcript.
    Under the spoken-not-written floors a short name spelled out is a handful of insertions, so it needs its own
    finding: a listener hears every letter.

    A word whose reading is its letters is not that defect (``letter_readings``). One the script writes as letters
    (A/B, I/O, U.S.) is not named. An all-caps token the producer's acronym pass spells (BFS) is a MINOR: the letters
    are the producer's choice, right for an initialism and wrong for a word written in caps, so it is shown, and moves
    no verdict."""
    from kitesforu_qa.harness import Artifact
    from kitesforu_qa.spelled_words import letter_readings, spelled_words

    pron = (((d.get("stages") or {}).get("job-audio") or {}).get("qa") or {}).get("pronunciation")
    if not isinstance(pron, dict) or pron.get("skipped") or pron.get("enabled") is False:
        return []
    heard = pron.get("transcript")
    turns = [said for _, said in Artifact.from_doc(d).turns if said.strip()]
    if not isinstance(heard, str) or not heard.strip() or not turns:
        return []
    readings = letter_readings(turns)
    spelled = spelled_words(turns, heard)
    words = [w for w in spelled if w not in readings]
    caps = [w for w in spelled if readings.get(w) == "caps"]

    def shown(found: list[str]) -> str:
        return ", ".join(f"'{w}' ({'-'.join(w.upper())})" for w in dict.fromkeys(found))

    issues = []
    if words:
        issues.append({"sev": "MAJOR", "surface": "job", "msg": (
            f"SPELLED OUT: the master voices {len(words)} script word(s) letter by letter: {shown(words)}, as the "
            "pronunciation check heard it; a listener hears a name or word spelled, not said")})
    if caps:
        issues.append({"sev": "MINOR", "surface": "job", "msg": (
            f"READ AS LETTERS: {len(caps)} all-caps script word(s) voiced letter by letter, as the producer's acronym "
            f"pass spells them: {shown(caps)}; right for an initialism, wrong for a word written in caps")})
    return issues


def _spelled_number_insertions(d: dict[str, Any], pron: dict[str, Any]) -> int:
    """The check's insertions that are a digit-written number of the script heard spelled out, from its stored
    transcript against the script's turns with no speaker labels, as the producer's reference (``spoken_reference``)
    writes them; 0 when either is missing."""
    from kitesforu_qa.harness import Artifact
    from kitesforu_qa.number_spelling import spelled_number_insertions

    heard = pron.get("transcript")
    script = "\n".join(said.strip() for _, said in Artifact.from_doc(d).turns if said.strip())
    if not isinstance(heard, str) or not heard.strip() or not script.strip():
        return 0
    return spelled_number_insertions(script, heard)


def _delivery_insertions(d: dict[str, Any], pron: dict[str, Any]) -> int:
    """The check's insertions that are an injected stammer or a directed laugh or sigh (``delivery_insertions``), from
    its stored transcript against the script's turns, with the job's genre when the record names one, and no stammer
    back for a job completed after the injector was retired; 0 when either text is missing. A stored transcript cut at
    its cap gives back only what its first part holds."""
    from kitesforu_qa.delivery_insertions import delivery_insertions, stammers_were_injected
    from kitesforu_qa.harness import Artifact

    heard = pron.get("transcript")
    turns = [(who, said) for who, said in Artifact.from_doc(d).turns if said.strip()]
    if not isinstance(heard, str) or not heard.strip() or not turns:
        return 0
    return delivery_insertions(turns, heard, _stammer_genre(d),
                               stammers_injected=stammers_were_injected(d.get("completed_at")))


def _stammer_genre(d: dict[str, Any]) -> str | None:
    """The genre the producer's dispatcher hands its disfluency pass (``tts_dispatcher.resolve_director_genre``): the
    story engine's, unless it is the umbrella "general", else the audio content type; None when the record has
    neither."""
    engine = ((d.get("preferences") or {}).get("_story_engine") or {}).get("primary_engine")
    if isinstance(engine, str) and engine.strip() and engine.strip().lower() != "general":
        return engine
    content_type = (d.get("audio_config") or {}).get("content_type")
    return content_type if isinstance(content_type, str) and content_type.strip() else None


def _length_issues(duration: float, asked_s: float | None) -> list[dict[str, str]]:
    """The video's length against the ask. Under Layer 0's floor (``hero_users/RUBRIC.md`` G0.5, the ratio the
    audio grade applies) is a BLOCKER; outside the ask ±:data:`LENGTH_TOLERANCE` is a MAJOR."""
    if not asked_s:
        return []
    if duration <= 0:
        return [{"sev": "MAJOR", "msg": (
            f"LENGTH UNJUDGED: the doc asks for {asked_s:.0f}s but ffprobe read no duration from the video")}]
    from kitesforu_qa.harness.checks.audio import DURATION_REQUEST_MIN_RATIO

    off = (duration - asked_s) / asked_s
    said = f"{duration:.1f}s against a {asked_s:.0f}s ask ({off:+.0%})"
    if duration < DURATION_REQUEST_MIN_RATIO * asked_s:
        return [{"sev": "BLOCKER", "msg": (
            f"LENGTH: {said}, under Layer 0's floor of {DURATION_REQUEST_MIN_RATIO:.0%} of the ask")}]
    if abs(off) > LENGTH_TOLERANCE:
        return [{"sev": "MAJOR", "msg": f"LENGTH: {said}, outside the ask ±{LENGTH_TOLERANCE:.0%}"}]
    return []


#: At most this many cut words are named in the issue; the count covers them all.
_CUT_WORDS_NAMED = 12


def _truncated_text_issues(frames: list[str]) -> list[dict[str, str]]:
    """Words that end in an ellipsis on the frames (``kitesforu_qa.truncated_text``), as one MAJOR naming each
    word and when it first shows; a MAJOR too when OCR read none of the frames, so a gate that could not read the
    text never passes it."""
    if not frames:
        return []  # no frames is already a BLOCKER from the pixel invariants
    from kitesforu_qa.truncated_text import read_cut_words, summarise

    found = summarise(read_cut_words(frames))
    if not found["read"]:
        return [{"sev": "MAJOR", "msg": (
            f"TRUNCATED-TEXT PROBE DID NOT RUN: OCR read none of the {len(frames)} frame(s) (is the tesseract "
            "binary installed? docker/Dockerfile installs it), so text cut short is unchecked")}]
    words = found["words"]
    if not words:
        return []
    shown = ", ".join(f"{w['shown']!r} at {_window(w['frames'][0])}" for w in words[:_CUT_WORDS_NAMED])
    more = f" and {len(words) - _CUT_WORDS_NAMED} more" if len(words) > _CUT_WORDS_NAMED else ""
    frames_hit = len({i for w in words for i in w["frames"]})
    return [{"sev": "MAJOR", "msg": (
        f"TRUNCATED TEXT: {len(words)} distinct word(s) end in an ellipsis on {frames_hit}/{found['read']} "
        f"frame(s) read: {shown}{more}. A renderer cut the text to fit its box, unless the ellipsis is authored: "
        "confirm on the frame")}]


def _captioned_video(vis: dict[str, Any], d: dict[str, Any]) -> tuple[str, str]:
    """The captioned MP4's URL and the field it was read from, or ``("", "")`` when the job carries none.

    ``visual.video_burned_url`` first: the export downloads it. Else ``outputs.clips[0].clip_url``, only when the
    born-short promotion stamped that clip (``_PROMOTED_SHORT_CLIP_SOURCE``) and it is not the watch render itself:
    the promotion falls back to ``video_url`` when no burn landed, and that file has no captions burned in. An
    unstamped clip is an episode's social audiogram, which is no copy of the video at all."""
    burned = str(vis.get("video_burned_url") or "").strip()
    if burned:
        return burned, "visual.video_burned_url"
    clips = (d.get("outputs") or {}).get("clips") or []
    first = clips[0] if clips and isinstance(clips[0], dict) else {}
    if first.get("source") != _PROMOTED_SHORT_CLIP_SOURCE:
        return "", ""
    clip_url = str(first.get("clip_url") or "").strip()
    if clip_url and clip_url != str(vis.get("video_url") or "").strip():
        return clip_url, "outputs.clips[0].clip_url"
    return "", ""


def _caption_burn_expected(vis: dict[str, Any]) -> str:
    """Why this job should carry a captioned MP4, or ``""`` when nothing on its doc says so.

    ``visual.video_caption_burn`` names the burn arm that produced the captioned master (kinetic, karaoke or vtt),
    and the producer writes it only when a burn landed. So a burn that failed every arm leaves no stamp, and the
    VTT is the other witness: every mux runs the burn with ``burn_captions=True`` and burns whenever
    ``visual.captions_vtt`` is non-empty (workers ``video_assembler.assemble_episode_video``)."""
    stamp = str(vis.get("video_caption_burn") or "").strip()
    if stamp:
        return f"visual.video_caption_burn={stamp}"
    if str(vis.get("captions_vtt") or "").strip():
        return "visual.captions_vtt is set, and every mux burns a captioned MP4 from it"
    return ""


def _missing_captioned(vis: dict[str, Any], readiness: VisualReadiness, *, now_ms: int) -> dict[str, Any]:
    """The captioned surface of a job that carries no captioned MP4: a MAJOR when caption burning was on, else
    ``ABSENT`` with nothing to grade.

    NOT YET is not MISSING. The producer writes ``ready`` with the clean master first and burns the captioned copy
    after it, in the same request, under the assembly lease it still holds (workers ``captioned_copy``; the burn took
    59-373 s when measured). So while a visuals lease is owned and unexpired, an absent copy is one still being
    made: the finding says so and when the lease ends, and stays a MAJOR, because nothing has graded that file yet."""
    why = _caption_burn_expected(vis)
    if not why:
        return {"url": "", "source": "", "verdict": "ABSENT", "issues": [],
                "why": "no captioned MP4, and nothing on the doc says a caption burn ran"}
    until_ms = readiness.live_lease_until_ms(now_ms)
    if until_ms is not None:
        until = time.strftime("%H:%M:%SZ", time.gmtime(until_ms / 1000))
        issues = [{"sev": "MAJOR", "surface": CAPTIONED, "msg": (
            f"CAPTIONED VIDEO NOT YET: caption burning is on ({why}) and no captioned MP4 has landed, but this job's "
            f"visuals pass still holds its lease (until {until}): the copy is made after the clean master goes ready. "
            "Re-run the gate once the lease ends; a copy still absent then is missing")}]
        return {"url": "", "source": "", "verdict": _verdict(issues), "issues": issues, "pending_until_ms": until_ms}
    issues = [{"sev": "MAJOR", "surface": CAPTIONED, "msg": (
        f"CAPTIONED VIDEO MISSING: caption burning is on ({why}) but the job carries no captioned MP4 "
        "(visual.video_burned_url is empty, and outputs.clips[0] is no promoted short clip apart from the uncaptioned "
        "watch video): "
        "the file a creator downloads and posts has no captions")}]
    return {"url": "", "source": "", "verdict": _verdict(issues), "issues": issues}


def _verdict(issues: list[dict[str, str]]) -> str:
    """FAIL on a BLOCKER, REVIEW on a MAJOR, else PASS_DETERMINISTIC. A MINOR is reported and moves nothing; the
    audio grade and the spelled-word check write one."""
    sevs = {i["sev"] for i in issues}
    return "FAIL" if "BLOCKER" in sevs else ("REVIEW" if "MAJOR" in sevs else "PASS_DETERMINISTIC")


def _not_surfaced(phase: str, why: str, readiness: VisualReadiness, producer: ProducerNoVideo) -> str:
    """Why a job with no ready video FAILs, saying only what the gate established."""
    if not producer.by_design:
        state = ", ".join(f"{field}={value}" for field, value in (("video_status", readiness.video_status),
                                                                  ("video_skip_reason", readiness.video_skip_reason))
                          if value)
        return (f"NOT SURFACED: the video is {phase} ({state or 'no video yet'}), and the producer's no-video reasons "
                f"could not be read ({producer.source}), so nothing says the job wanted no video")
    if phase == PHASE_NO_VIDEO:
        return (f"NOT SURFACED: no video is coming ({why}), but {readiness.video_skip_reason} does not say the job "
                "wanted none: the producer stamps it on jobs that asked for a video too, so the audio is not graded "
                "in the video's place")
    return f"NOT SURFACED: the video is {phase} ({why}), not the master the watch page shows"


class ProducerNoVideo(NamedTuple):
    """What the producer says about a job with no video: the reasons it never re-renders (``by_design``), the one of
    them that says the job asked for no visuals (``opted_out``), and where both were read (``source``). Empty when
    they could not be read, and ``source`` then says why."""
    by_design: frozenset[str]
    opted_out: str
    source: str


def _producer_no_video_reasons() -> ProducerNoVideo:
    """The producer's no-video reasons and where they were read, or none and why not.

    Read by ``verification_job``'s readers of the producer's file, from ``WORKERS_SRC`` (a tree's ``src``) when set,
    else from ``verification_job.workers_repo()`` at ``origin/main``: the checkout the wait reads, wherever this tree
    is. Never a working tree: a lane's branch is not what serves. With no reasons, no skip reason can say a job wanted
    no video, so a job without a ready video stays NOT SURFACED: an artifact the gate cannot classify is never graded
    as audio."""
    scripts = os.path.dirname(os.path.abspath(__file__))
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from verification_job import (
        SKIP_REASONS_FILE,
        PricingUnavailable,
        producer_no_video_reasons,
        producer_opted_out_reason,
        workers_repo,
    )

    def read(src: str, source: str) -> ProducerNoVideo:
        return ProducerNoVideo(frozenset(producer_no_video_reasons(src)), producer_opted_out_reason(src), source)

    explicit = os.environ.get("WORKERS_SRC", "").strip()
    repo = workers_repo()
    try:
        if explicit:
            return read(explicit, f"WORKERS_SRC={explicit}")
        sha = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", "origin/main^{commit}"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()
        if not sha:
            return ProducerNoVideo(frozenset(), "", f"no origin/main in {repo}: set KFU_WORKERS_REPO or WORKERS_SRC")
        archive = subprocess.run(["git", "-C", repo, "archive", sha, "--", SKIP_REASONS_FILE], capture_output=True,
                                 stdin=subprocess.DEVNULL)
        if archive.returncode != 0:
            return ProducerNoVideo(frozenset(), "", f"kitesforu-workers {sha[:12]} has no {SKIP_REASONS_FILE}")
        with tempfile.TemporaryDirectory(prefix="ag-producer-") as tree:
            subprocess.run(["tar", "-x", "-C", tree], input=archive.stdout, check=True, capture_output=True)
            return read(os.path.join(tree, "src"), f"kitesforu-workers origin/main {sha[:12]}")
    except (PricingUnavailable, OSError, subprocess.SubprocessError) as exc:
        return ProducerNoVideo(frozenset(), "", f"{type(exc).__name__}: {exc}")


#: Layer 0's duration gate, ``hero_users/RUBRIC.md`` G0.5: measured >= ~60% of requested, and "any one trips ->
#: FAIL". The battery rates that check medium, advisory to its other readers; this gate is Layer 0.
_AUDIO_LAYER0_CHECKS = frozenset({"audio.duration_vs_requested"})


def _grade_audio(job_id: str, d: dict[str, Any], topic: str, no_video: str, frames_dir: str | None,
                 persona: str | None) -> dict[str, Any]:
    """Grade a job that asked for no visuals as the AUDIO its listener opens, never as a missing video.

    The master is ``outputs.audio_url``: what the audio combiner writes, and the first field the api's one reader
    (``signed_url.master_audio_url``) serves to ``/watch``. It is graded by the harness's own audio battery (the
    ``audio-mix`` dimension of ``harness/checks/audio.py``), never a second copy of it: the true duration against
    the ask (``duration_vs_requested``) and against the transcript's words (``not_truncated``), loudness by ebur128
    (``loudness_in_target_range``, ``lra_in_genre_band``, ``no_clipping``) and long silences (``no_long_silence``).
    A failed check at a severity the battery gates on is a BLOCKER, as the battery gates itself, and so is Layer 0's
    duration gate; a medium one is MAJOR (REVIEW); a low one is MINOR. The transcript, the words the master was voiced from, goes
    to the listening critic, which has no frames to read."""
    url = str((d.get("outputs") or {}).get("audio_url") or "").strip()
    out: dict[str, Any] = {"job_id": job_id, "topic": topic, "audio_only": True, "no_video": no_video,
                           "audio_url": url, "num_frames": 0, "frames_dir": frames_dir or ""}
    if not url:
        return {**out, "verdict": "FAIL", "issues": [{"sev": "BLOCKER", "msg": (
            "NOT SURFACED: no video by design, and outputs.audio_url is empty: there is no audio master to open")}]}
    tmp = os.path.join(tempfile.gettempdir(), f"ag_{job_id}.audio")
    if not _fetch_master(url, tmp):
        return {**out, "verdict": "FAIL", "issues": [{"sev": "BLOCKER", "msg": f"artifact not fetchable: {url}"}]}
    from kitesforu_qa.harness import Artifact, run_dimension

    art = Artifact.from_doc(d, audio_path=tmp)
    duration = art.audio_duration_s
    if duration <= 0:
        return {**out, "verdict": "FAIL", "issues": [{"sev": "BLOCKER", "msg": (
            f"NOT AUDIO: ffprobe read no duration from the fetched artifact ({url})")}]}
    checks = run_dimension(art, "audio-mix").data["checks"]
    issues = [_audio_issue(c) for c in checks if not c["skipped"] and not c["passed"]]
    if all(c["skipped"] for c in checks):
        issues.append({"sev": "BLOCKER", "msg": "NO AUDIO CHECK RAN: every check in the audio battery skipped"})
    transcript = _transcript(art)
    if not transcript["words"]:
        issues.append({"sev": "MAJOR", "msg": (
            "NO TRANSCRIPT: the job carries no script dialogue, so nothing says what the master should say")})
    issues.extend(_spoken_not_written_issues(d))
    issues.extend(_spelled_word_issues(d))
    return {**out, "duration": duration, "verdict": _verdict(issues), "issues": issues,
            "audio_checks": [{k: c[k] for k in ("check_id", "severity", "passed", "skipped", "evidence")}
                             for c in checks],
            "transcript": transcript, "persona": persona or None,
            "next": _adversary_brief(persona, audio_only=True)}


def _audio_issue(check: dict[str, Any]) -> dict[str, str]:
    """One failed battery check as a gate issue, at the level ``_grade_audio`` states. The severities that block are
    the battery's own, imported and never copied: a copy fails open when the battery's set changes."""
    from kitesforu_qa.harness.battery import _GATING

    sev = check.get("severity")
    if sev in _GATING or check.get("check_id") in _AUDIO_LAYER0_CHECKS:
        level = "BLOCKER"
    else:
        level = "MAJOR" if sev == "medium" else "MINOR"
    return {"sev": level, "msg": f"{check['check_id']} ({sev}): {check.get('evidence') or check.get('error') or ''}"}


def _transcript(art: Any) -> dict[str, Any]:
    """The words the master was voiced from, the job's script dialogue as ``Artifact.turns`` reads it: one
    ``speaker: text`` line per turn."""
    turns = [(who.strip(), said.strip()) for who, said in art.turns]
    turns = [(who, said) for who, said in turns if said]
    return {"lines": len(turns), "words": sum(len(said.split()) for _, said in turns),
            "text": "\n".join(f"{who}: {said}" if who else said for who, said in turns)}


#: The surface each persona was written for, read from its own YAML rather than re-listed here.
#: `load_persona` renders 10 of the 17 declared fields and drops `surface`, so a persona could be
#: pointed at an artifact it was never designed to judge with nothing to notice — an AUDIO-ONLY
#: reviewer handed a directory of video frames, for one. The #172 design lens found it; the typo
#: path raises loudly and this path was silent, which is the same defect one axis over. Rather
#: than restrict the flag (a general `--persona` is genuinely useful for cross-checking), the
#: brief now STATES the surface so the reviewer can flag the mismatch itself.
def _surface_note(persona: str | None, *, audio_only: bool = False) -> str:
    """One line naming the surface the persona was authored for, or "" when it declares none."""
    if not persona:
        return ""
    import yaml

    d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "hero_users", "personas")
    try:
        with open(os.path.join(d, f"{persona}.yaml")) as fh:
            raw = yaml.safe_load(fh.read()) or {}
        surface = str(raw.get("surface") or "").strip() if isinstance(raw, dict) else ""
    except Exception:  # noqa: BLE001 — a brief must never fail to render over a missing field
        return ""
    if not surface:
        return ""
    shown, judged_from = (("an audio master and its transcript; the job has no video by design", "the audio")
                          if audio_only else ("frames from a rendered video", "these frames"))
    return (
        f"THE SURFACE YOU WERE WRITTEN FOR: {surface}. You are being shown {shown}. If that is not your "
        f"surface, say so FIRST and judge only what you can legitimately judge from {judged_from} — do not "
        f"stretch your lens to cover an artifact it does not fit.\n\n"
    )


def _adversary_brief(persona: str | None, *, audio_only: bool = False) -> str:
    """The instruction the ADVERSARY step is run under.

    Default, when `--persona` is omitted: the generic refute-ship-ready brief alone, naming where both surfaces'
    frames are.

    With a persona: the routed HERO USER's own brief, loaded from `hero_users/personas/`. Rule 02
    routes a story to Nadia, a social short to Sofia, any audio to Aarav — and until now there was
    no way to say so. The gate emitted frames and a generic instruction, so the persona system and
    the frame system could not meet: `story_judge.py` can run a persona but reads only the SCRIPT
    (its prompt says voice, music and visuals are graded elsewhere), and this gate has the frames
    but no persona. This is the one line that joins them.

    WHY THIS COEXISTS WITH `.claude/workflows/hero-user-verification.js`, which already routes a
    persona over this gate's frames (#172 design lens). That workflow delegates RENDERING to the
    agent — it tells the agent to read the YAML itself, so its critic sees all 17 declared keys.
    This function is the first actual RENDERER, and it exists because `story_judge --persona` needs
    one and an agent prompt cannot be reused from Python. They are two readers of one config with
    different field coverage (17 keys vs the 10 `load_persona` renders), which is a split brain and
    WILL drift. It is written down rather than fixed here because collapsing them means deciding
    whether the workflow should shell out to this gate — a bigger call than this PR. Filed.

    Reuses `story_judge.load_persona` rather than re-rendering the YAML — one owner for what a
    persona brief looks like. A typo RAISES there with the valid names, deliberately: a silent
    fallback would produce a confident verdict from the wrong reviewer.

    An AUDIO-ONLY job (no video by design) gets the listening brief: it has no frames, and "read every
    frame" would send its reviewer to an empty directory.
    """
    base = ("Run the ADVERSARY: a fresh vision agent Reads every frame of each surface: the frames in "
            "frames_dir itself (the video the player streams) and those in frames_dir/captioned/ (the "
            "captioned MP4 a creator downloads and posts, when it is its own file), told to REFUTE 'ship-ready' "
            "vs the spec (on-topic? text cut? coherent? every spoken line captioned, one caption layer, no "
            "caption over a label?). Verdict is final only after that + the receipt in .claude/acceptance/.")
    observe = ("YOU ARE REVIEWING THE DELIVERED VIDEO, not a script. Read EVERY frame in `frames_dir` (the "
               "video the player streams) and in `frames_dir/captioned/` (the captioned MP4, when it is its "
               "own file) — "
               "they are sampled across the FULL duration at fps=1/3, so judge the whole piece and never "
               "one hero frame. Defects first, verdict last. Refute 'ship-ready' by default; a review "
               "that agrees to be agreeable is a failed review. Name the exact frame and the exact thing "
               "that is wrong with it.\n\n")
    if audio_only:
        base = ("Run the ADVERSARY: a fresh agent LISTENS to the master at audio_url across its FULL duration, "
                "with local tools only ($0: ffmpeg, a local whisper with word timestamps; never a paid "
                "transcription API), beside `transcript`, told to REFUTE 'ship-ready' vs the spec (on-topic? "
                "audible to the last word? paced? pronounced right?). The job has no video by design: there are "
                "no frames. Verdict is final only after that + the receipt in .claude/acceptance/.")
        observe = ("YOU ARE REVIEWING THE DELIVERED AUDIO, not a script and not a video: the job has no video by "
                   "design. Listen to the WHOLE master at `audio_url`, start to finish, with `transcript` beside "
                   "it, and never one excerpt. Defects first, verdict last. Refute 'ship-ready' by default; a "
                   "review that agrees to be agreeable is a failed review. Name the exact timestamp and the exact "
                   "thing that is wrong there.\n\n")
    if not persona:
        return base
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from story_judge import is_typical_persona, load_persona

    brief = load_persona(persona)
    if is_typical_persona(persona):
        observe, base = _typical_user_brief(audio_only=audio_only)
    return f"{brief}\n\n{_surface_note(persona, audio_only=audio_only)}{observe}{base}"


#: A typical user's verdict is a person's reaction, not the gate's: the spec check still runs beside it.
_SPEC_CHECK_BESIDE = ("A typical user never closes the gate alone: the gate's own SPEC CHECK still runs beside "
                      "her, as a separate agent and not as her, against the spec ")


def _typical_user_brief(*, audio_only: bool) -> tuple[str, str]:
    """The observe line and the run line for a typical user (`harshness: typical`).

    A typical user is an ordinary person with a real reason to use the product, not a critic: she
    meets the artifact once, as she would on her phone or in her car, and says when she would have
    stopped, whether she would finish it and whether she would share it. The expert's refute-by-default
    frame would make her an expert under another name.
    """
    if audio_only:
        observe = ("YOU ARE AN ORDINARY PERSON, NOT A CRITIC, and this is the DELIVERED AUDIO: the job has no video "
                   "by design. Listen to the master at `audio_url` ONCE, start to finish, as you would in your car "
                   "or at home, with `transcript` beside it. Note the second you would have switched it off "
                   "(stopped_at_s; null if you would finish). Then say plainly, in your own words: did it do what "
                   "you asked for, was it interesting, would you finish it (would_finish), would you share it "
                   "(would_share)? You owe it nothing. Name what lost you, with its timestamp, before any verdict.\n\n")
        base = ("Run the TYPICAL USER: a fresh agent, as the person above, LISTENS to the master at audio_url ONCE, "
                "start to finish, with local tools only ($0: ffmpeg, a local whisper with word timestamps; never a "
                "paid transcription API), and answers stopped_at_s, would_finish and would_share. The job has no "
                "video by design: there are no frames. " + _SPEC_CHECK_BESIDE + "(on-topic? audible to the last "
                "word? paced? pronounced right?). Verdict is final only after both + the receipt in "
                ".claude/acceptance/.")
        return observe, base
    observe = ("YOU ARE AN ORDINARY PERSON, NOT A CRITIC, and this is the DELIVERED VIDEO: the frames in `frames_dir` "
               "(the video the player streams) and in `frames_dir/captioned/` (the captioned MP4, when it is its own "
               "file) are it, sampled across its full length. Watch it ONCE, in order, start to finish, as you would "
               "on your phone. Note the second you would have scrolled away (stopped_at_s; null if you would "
               "finish). Then say plainly, in your own words: did it do what you asked for, was it interesting, would "
               "you finish it (would_finish), would you share it (would_share)? You owe it nothing. Name what lost "
               "you, with its frame, before any verdict.\n\n")
    base = ("Run the TYPICAL USER: a fresh vision agent, as the person above, watches the frames in frames_dir (and "
            "frames_dir/captioned/, when it is its own file) ONCE, in order, and answers stopped_at_s, would_finish "
            "and would_share. " + _SPEC_CHECK_BESIDE + "(on-topic? text cut? coherent? every spoken line captioned, "
            "one caption layer, no caption over a label?). Verdict is final only after both + the receipt in "
            ".claude/acceptance/.")
    return observe, base


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job-id", required=True)
    ap.add_argument("--frames-dir", default=None)
    ap.add_argument(
        "--persona", default="",
        help=("Review as a HERO USER from hero_users/personas/ (nadia-story-listener, "
              "sofia-creator, aarav-audio, elena-ld, maya-student, marcus-technical, "
              "priya-jobseeker; or a typical user: rosa-bakery-owner, dev-commuter, grace-bedtime-parent, "
              "walter-history-retiree). Rule 02 routes story->Nadia, social-short->Sofia, audio->Aarav. A typical "
              "user (harshness: typical) gets the ordinary-person brief, never the refute one. "
              "Omitted = the generic adversary brief alone."),
    )
    a = ap.parse_args()
    for k in ("GRPC_VERBOSITY", "GLOG_minloglevel"):
        os.environ.setdefault(k, "NONE" if "GRPC" in k else "3")
    # Resolve the persona BEFORE `run_gate` pays for the artifact download, ffprobe, the ffmpeg
    # extraction and the numpy probe. `_adversary_brief` is built in run_gate's return dict, so a
    # mistyped name used to raise only AFTER all of that: measured by the #172 latency lens at 1.22s
    # for a 66s local clip, and a 10-minute episode adds the master download plus 5.4s of extraction
    # before the traceback. The names are long and hyphenated, which is the input that gets
    # mistyped. Raising here costs one file stat.
    if a.persona:
        from story_judge import load_persona

        load_persona(a.persona)
    res = run_gate(a.job_id, a.frames_dir, a.persona or None)
    print(json.dumps(res, indent=2))
    if res["verdict"] in ("NOT_FOUND", "AMBIGUOUS_ID"):
        return 2  # the gate never looked at an artifact: not a FAIL (1) about one
    return 0 if res["verdict"] in ("PASS_DETERMINISTIC", "REVIEW") else 1


if __name__ == "__main__":
    sys.exit(main())
