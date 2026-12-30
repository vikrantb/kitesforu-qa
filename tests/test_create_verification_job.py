"""create_verification_job.sh, end to end, with NOTHING sent: kitesforu-qa #175 round 4.

Every run here is either ``--dry-run`` (exits before any request) or the sending path with ``curl``
replaced by a stub on PATH. ``gcloud``, ``wget`` and ``nc`` are stubs that log the call and exit 99,
``sleep`` returns at once, ``API_BASE`` and the proxies point at a dead port, and ``TEST_API_KEY``
is a dummy, so Secret Manager is never asked. The script under test is a COPY whose one changed line
is ``ACK_FILE`` (asserted), pointed at a temp file. The real founder ACK file is never read or
touched.

A purchase is priced by the workers functions that select and price it (``hero_clip_choice`` and friends), and a
wait ends early only on the workers' by-design no-video reasons (``video_skip_reasons``): #175 depends on the
kitesforu-workers PR #3280 that adds them. The ``workers_src`` and ``producer_reasons`` fixtures
(``tests/conftest.py``, helpers in ``tests/producer_tree.py``) extract ``src/workers`` + ``config/model_catalog.csv``
from the first of kitesforu-workers ``origin/main`` and that PR's branch that HAS both, once per session, and say
which. Those tests SKIP only when no checkout has them. When the checkout imports but prices wrongly, they FAIL.
Pricing runs under the workers venv's python (``KFU_WORKERS_PYTHON``), as the script does.

Offline and $0.
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import pytest

QA = Path(__file__).resolve().parents[1]
SCRIPTS = QA / "scripts"
SCRIPT = SCRIPTS / "create_verification_job.sh"
DEAD = "http://127.0.0.1:9"

sys.path.insert(0, str(SCRIPTS))
import verification_job  # noqa: E402  (stdlib-only at import)
# The producer tree, the interpreter and the `workers_src` / `producer_reasons` fixtures are shared with the
# readiness tests: tests/producer_tree.py and tests/conftest.py.
from producer_tree import SEAM, SKIP_REASONS  # noqa: E402
from producer_tree import workers_python as _workers_python  # noqa: E402
from producer_tree import workers_repo as _workers_repo  # noqa: E402


@pytest.fixture
def harness(tmp_path):
    return Harness(tmp_path)


class Harness:
    """A scratch copy of the script plus stubbed network binaries."""

    def __init__(self, root: Path):
        self.root = root
        self.bin = root / "bin"
        self.bin.mkdir()
        self.log = root / "stub.log"
        self.seq = root / "status.seq"
        self.pos = root / "status.pos"
        self.ack = root / "FOUNDER_SPEND_ACK"
        self.copy = root / "scripts"
        self.copy.mkdir()
        for name in ("verification_job.py", "verification_flows.py", "verification_intake.py"):
            shutil.copy2(SCRIPTS / name, self.copy / name)
        (root / "src" / "kitesforu_qa").mkdir(parents=True)
        # The package files the script and its modules read: the terminal list, the ONE readiness rule, and the
        # intake run's stream reader and execute-reply reader (all stdlib only).
        for name in ("__init__.py", "job_status.py", "visual_readiness.py", "settled_clips.py", "event_stream.py",
                     "execute_reply.py"):
            shutil.copy2(QA / "src" / "kitesforu_qa" / name, root / "src" / "kitesforu_qa" / name)
        original = SCRIPT.read_text()
        rewritten = re.sub(r'^ACK_FILE=".*"$', f'ACK_FILE="{self.ack}"', original, flags=re.M)
        changed = [a for a, b in zip(original.splitlines(), rewritten.splitlines()) if a != b]
        assert len(changed) == 1 and changed[0].startswith("ACK_FILE="), changed
        self.script = self.copy / "create_verification_job.sh"
        self.script.write_text(rewritten)
        self._stub("curl", CURL_STUB)
        for name in ("gcloud", "wget", "nc"):
            self._stub(name, f'#!/bin/bash\necho "{name} $*" >> "$STUB_LOG"\nexit 99\n')
        self._stub("sleep", '#!/bin/bash\necho "sleep $*" >> "$STUB_LOG"\nexit 0\n')
        self.statuses([])

    def _stub(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)

    def statuses(self, lines: Sequence[str]) -> None:
        """What successive GET /status calls return: a JSON body, or EXIT<n> for a transport failure."""
        self.seq.write_text("".join(f"{line}\n" for line in lines))
        self.pos.write_text("0")

    def fresh_ack(self) -> None:
        self.ack.write_text("")
        os.utime(self.ack, None)

    def env(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        """The environment every run gets: stubs first on PATH, dead endpoints, a dummy key."""
        full = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": os.environ.get("HOME", ""),
            "TMPDIR": str(self.root),
            "API_BASE": DEAD, "HTTPS_PROXY": DEAD, "HTTP_PROXY": DEAD,
            "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistent", "CLOUDSDK_CONFIG": "/nonexistent",
            "TEST_API_KEY": "dummy-test-key",
            "STUB_LOG": str(self.log), "STUB_STATUS_SEQ": str(self.seq), "STUB_SEQ_POS": str(self.pos),
            "STUB_POST_RESPONSE": '{"job_id": "job_test_1"}',
        }
        wpy = _workers_python()
        if wpy:
            full["KFU_WORKERS_PYTHON"] = wpy
        full.update(extra or {})
        return full

    def run(self, *args: str, env: Optional[Dict[str, str]] = None, timeout: int = 180) -> subprocess.CompletedProcess:
        return subprocess.run(["/bin/bash", str(self.script), *args], env=self.env(env), capture_output=True,
                              text=True, timeout=timeout)

    def calls(self, prefix: str = "") -> List[List[str]]:
        if not self.log.exists():
            return []
        out = []
        for line in self.log.read_text().splitlines():
            parts = line.split("\x1f") if "\x1f" in line else line.split(" ")
            if parts and parts[0].startswith(prefix):
                out.append(parts)
        return out

    def gets(self) -> int:
        return sum(1 for c in self.calls("curl") if "POST" not in c)


CURL_STUB = r"""#!/bin/bash
{ printf 'curl'; for a in "$@"; do printf '\x1f%s' "$a"; done; printf '\n'; } >> "$STUB_LOG"
for a in "$@"; do
  if [[ "$a" == "POST" ]]; then
    [[ -n "${STUB_POST_EXIT:-}" ]] && exit "$STUB_POST_EXIT"
    [[ -n "${STUB_POST_DELAY:-}" ]] && /bin/sleep "$STUB_POST_DELAY"
    printf '%s' "$STUB_POST_RESPONSE"
    for b in "$@"; do [[ "$b" == *"%{http_code}"* ]] && printf '\n%s' "${STUB_POST_HTTP:-200}"; done
    exit 0
  fi
done
[[ -n "${STUB_GET_DELAY:-}" ]] && /bin/sleep "$STUB_GET_DELAY"
n=$(cat "$STUB_SEQ_POS"); total=$(wc -l < "$STUB_STATUS_SEQ" | tr -d ' ')
(( total == 0 )) && exit 7
idx=$(( n < total ? n + 1 : total ))
echo $(( n + 1 )) > "$STUB_SEQ_POS"
line=$(sed -n "${idx}p" "$STUB_STATUS_SEQ")
if [[ "$line" == EXIT* ]]; then exit "${line#EXIT}"; fi
printf '%s' "$line"
"""


_SIGN_SEQ = iter(range(10**6))


def snap(status: str, *, wants_visuals: bool = False, video: bool = False, hero: int = 0,
         visual_status: Optional[str] = None, quality_tier: str = "low",
         visual_options: Optional[dict] = None, video_status: Optional[str] = None,
         skip: Optional[str] = None, settle: str = "set", stills_as_hero: int = 0, salt: str = "",
         signed: bool = False, top_level_video: bool = True, visual_extra: Optional[dict] = None) -> str:
    """A ``GET /status`` body. The visual compartment is the shape the api surfaces (the whole stored
    compartment, re-signed): ``hero`` clips by the producer's predicate (``video_hero`` + ``render_mode
    video``), ``stills_as_hero`` reclaimed stills stamped ``video_hero`` (code critic F2), the ladder
    (``video_status``), the skip reason and the settle stamp (``set``/``null``/``absent``). ``salt`` changes
    the array's content; ``signed`` re-signs the poster clip's URL as every real read does."""
    doc: dict = {"status": status, "wants_visuals": wants_visuals, "quality_tier": quality_tier,
                 "inputs": {"quality_tier": quality_tier}}
    if visual_options is not None:
        doc["inputs"]["visual_options"] = visual_options
    if visual_status or video or hero or video_status or skip or stills_as_hero:
        clips = [{"beat_index": i, "modality": "video_hero", "render_mode": "video",
                  "asset_uri": f"gs://b/hero{i}.mp4"} for i in range(hero)]
        clips += [{"beat_index": 50 + i, "modality": "video_hero", "render_mode": "still",
                   "asset_uri": f"gs://b/still{i}.png"} for i in range(stills_as_hero)]
        clips.append({"beat_index": 99, "modality": "scene_image", "render_mode": "still",
                      "asset_uri": f"gs://b/scene{salt}.png"})
        if signed:
            clips[0]["asset_uri"] = (clips[0]["asset_uri"].replace("gs://b/", "https://storage.googleapis.com/b/")
                                     + f"?X-Goog-Signature={next(_SIGN_SEQ):08x}")
        visual: dict = {"status": visual_status or "done", "clips": clips}
        if video:
            visual["video_url"] = "https://storage.googleapis.com/b/v.mp4?X-Goog-Signature=abc"
            if top_level_video:
                doc["video_url"] = "https://storage.googleapis.com/b/v.mp4?X-Goog-Signature=abc"
        if video_status:
            visual["video_status"] = video_status
        if skip:
            visual["video_skip_reason"] = skip
        if settle == "set":
            visual["clips_settled_at"] = "2026-10-10T10:00:00+00:00"
        elif settle == "null":
            visual["clips_settled_at"] = None
        visual.update(visual_extra or {})
        doc["visual"] = visual
    return json.dumps(doc)


PAID_VO = {"real_images": True, "max_images": 3, "motion_clips": 2}


# ---------------------------------------------------------------------------------------------
# The default requests did not move
# ---------------------------------------------------------------------------------------------

EXPECTED_DEFAULT_BODY = (
    '{"topic": "pipeline verification", "duration_min": 0.167, "style": "Explainer", '
    '"quality_tier": "low", "economy_mode": true, "intro_enabled": false, "allow_premium": false, '
    '"skip_clarifier": true, "language": "en-US", "wants_visuals": false, "visuals_opt_out": true}'
)


def test_the_default_t3_request_is_byte_identical_and_reads_no_repo(harness):
    r = harness.run("--dry-run", env={"KFU_WORKERS_REPO": "/nonexistent"})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == EXPECTED_DEFAULT_BODY
    assert "est=~$0.025" in r.stderr
    assert harness.calls() == [], "a dry run called a network binary"


# ---------------------------------------------------------------------------------------------
# FIX NOW: the estimate is computed FROM the payload
# ---------------------------------------------------------------------------------------------

def _est(stderr: str) -> str:
    m = re.search(r"^Creating verification job: .* est=(.*)$", stderr, flags=re.M)
    assert m, stderr
    return m.group(1)


#: Run under the workers interpreter: the producer's own grant for one request body, on the job documents the api writes
#: for it (kitesforu-api ``podcast_services.create_job``), over the owners a plan cannot see. Built here, apart from
#: ``verification_job.producer_job_doc``, so the pin does not grade the estimator with its own reading of the api.
_BODY_GRANT_PROBE = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from workers.stages.visuals.flags import job_opted_in
from workers.stages.visuals.policy import policy_for_job, scene_budget_for
body, short = json.loads(sys.argv[2]), sys.argv[3] == "true"
vo = body.get("visual_options") or {}
grants = []
# The paid SubscriptionTier values (a free subscription's purchase is dropped by the api, and check-stored refuses that
# run), the API key's own identity and a real account, premium either way.
for sub in ("enthu", "pro", "pro_plus", "ultimate"):
    for owner in ("test_user_e2e", "user_synthetic_owner"):
        for premium in (False, True):
            doc = {"user_id": owner, "subscription_tier": sub, "allow_premium": premium,
                   "quality_tier": body["quality_tier"], "inputs": {"duration_min": body["duration_min"]}}
            if vo:
                doc["visual_options"] = dict(vo)
            if body.get("wants_visuals") is True or vo.get("real_images") or vo.get("motion_clips"):
                doc["wants_visuals"] = True
            if short:
                doc["format"] = "short_video"
            p = policy_for_job(doc)
            b = scene_budget_for(doc, p, opted_in=job_opted_in(doc), born_short=short)
            bought = getattr(p, "purchased_hero_budget", None)
            heroes = [h for h in (p.hero_budget, bought) if h is not None and h.max_hero_clips_per_job > 0]
            clips = max([h.max_hero_clips_per_job for h in heroes] or [0])
            job_usd = max([h.total_usd_cap() for h in heroes] or [0.0])
            grants.append({"stills": b.granted, "allow_paid": b.allow_paid, "clips": clips if p.allow_veo_hero else 0,
                           "clip_job_usd": job_usd if p.allow_veo_hero else 0.0, "owner": owner, "sub": sub})
print(json.dumps({"stills": max(g["stills"] for g in grants), "allow_paid": any(g["allow_paid"] for g in grants),
                  "clips": max(g["clips"] for g in grants), "clip_job_usd": max(g["clip_job_usd"] for g in grants),
                  "grants": grants}))
'''

_GRANTS: Dict[str, dict] = {}


def _producer_grant(workers_src: str, body: dict, *, short: bool = False) -> dict:
    """The most the producer grants ``body``: ``stills``, ``allow_paid``, ``clips``, and each owner's ``grants``."""
    key = json.dumps([workers_src, body, short], sort_keys=True)
    if key not in _GRANTS:
        py = _workers_python()
        if not py:
            pytest.skip("no kitesforu-workers venv (set KFU_WORKERS_PYTHON): SKIPPED, not passed")
        probe = subprocess.run([py, "-I", "-c", _BODY_GRANT_PROBE, workers_src, json.dumps(body),
                                "true" if short else "false"], capture_output=True, text=True, timeout=180)
        assert probe.returncode == 0, probe.stderr[-2000:]
        _GRANTS[key] = json.loads(probe.stdout.strip().splitlines()[-1])
    return _GRANTS[key]


_CLIP_TERM = r"(?:up to )?(\d+) paid clip\(s\)(?: \((\d+) bought\))? \$([\d.]+)(?:-([\d.]+))?"
_STILL_TERM = r"up to (\d+) paid still\(s\)(?: \((\d+) bought\))? \$([\d.]+)(?:-([\d.]+))?"


@pytest.mark.parametrize("tier,clips,stills", [
    ("low", "2", "on"), ("medium", "2", "on"), ("high", "2", "on"),
    # A real owner at ultra is granted the plan's clips on fiction when it bought fewer (workers #3731).
    ("ultra", "1", "on"),
    # A clips-only purchase keeps the plan's stills, with paid generation open (workers #3731).
    ("medium", "1", "off"),
])
def test_the_estimate_counts_what_the_producer_grants_for_the_body(harness, workers_src, tier, clips, stills):
    """The counts priced are the producer's grant for this body (its own policy_for_job and scene_budget_for, the
    largest over every owner the plan cannot see), never fewer, and every owner's grant is inside them. The ACK reason
    still names what the body orders. On a workers tree where a purchase replaces the plan, the grant is the order."""
    r = harness.run("--dry-run", "--tier", tier, "--duration", "2.0", "--motion-clips", clips, "--paid-stills", stills,
                    env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    body = json.loads(r.stdout)
    vo = body["visual_options"]
    grant = _producer_grant(workers_src, body)
    est = _est(r.stderr)
    assert f"motion_clips={vo['motion_clips']} " in r.stderr
    assert (f"paid_stills={vo['max_images']} " in r.stderr) is (vo["max_images"] > 0)
    m = re.search(_CLIP_TERM, est)
    assert m and int(m.group(1)) == grant["clips"] >= vo["motion_clips"], (grant, est)
    assert int(m.group(2) or m.group(1)) == vo["motion_clips"], est
    # The money is the per-unit rows times the counts, and the total is the sum. A clip costs the SERVING cell (fal
    # bound: the serving worker carries FAL_KEY) at the low end, for each clip bought, and the dearest reachable cell,
    # fal or failover, at the high end, for each clip the producer may grant (#175 round-5 cost F3).
    # An anchored cell needs a plate, and a plate needs paid generation: bought stills, or a grant that opens it.
    anchors = vo["max_images"] > 0 or grant["allow_paid"]
    cells = _clip_cells(r.stderr)
    clip_lo = min(v for k, v in cells.items() if k.startswith("fal:") and (anchors or ":plain:" in k))
    clip_hi = max(v for k, v in cells.items() if anchors or ":plain:" in k)
    assert abs(float(m.group(3)) - vo["motion_clips"] * clip_lo) < 0.006
    # The producer refuses a clip past its per-job clip ceiling, so the high end stops there, but never below the
    # clips bought at the dearest cell (cost lens, #233's round).
    clip_ceiling = max(vo["motion_clips"] * clip_hi, min(grant["clips"] * clip_hi, grant["clip_job_usd"]))
    assert abs(float(m.group(4) or m.group(3)) - clip_ceiling) < 0.006, (grant, est)
    assert "visuals authors ~$0-0.15" in est
    if grant["stills"] == 0:   # a tree where a clips-only purchase replaces the plan: no paid still, no plate
        assert not grant["allow_paid"] and "paid still" not in est and "plate" not in est, (grant, est)
        return
    lo_still, hi_still = _still_rows(r.stderr)
    m = re.search(_STILL_TERM, est)
    assert m and int(m.group(1)) == grant["stills"] >= vo["max_images"], (grant, est)
    assert int(m.group(2) or m.group(1)) == vo["max_images"], est
    assert abs(float(m.group(3)) - vo["max_images"] * lo_still) < 0.0006
    assert abs(float(m.group(4)) - grant["stills"] * hi_still * 2) < 0.006
    # One plan's other paid pictures are in the total (cost F1, F2).
    assert re.search(r"up to \d relimage base\(s\) \$0-[\d.]+", est), est
    assert re.search(r"up to 4 character plate\(s\) \$0-[\d.]+", est), est
    if tier == "low":   # the low band's text is its range; the high band prints two ranges in words
        head, rest = est.split(" = ", 1)
        lo_total, hi_total = (float(x) for x in re.match(r"~\$([\d.]+)-([\d.]+)$", head).groups())
        lows = highs = 0.0
        for term in rest.split(" + "):
            m = re.search(r"\$([\d.]+)(?:-([\d.]+))?", re.sub(r"\(measured[^)]*\)", "", term))
            assert m, term
            lows, highs = lows + float(m.group(1)), highs + float(m.group(2) or m.group(1))
        assert abs(lows - lo_total) < 0.011 and abs(highs - hi_total) < 0.011, ("the total is not the sum", est)


_SHAPE_RE = r"(plain-beat-of-anchored-pass|anchored|plain) (\S+) (first_frame|reference) (\d+)s \$([\d.]+)"


def _clip_cells(stderr: str) -> Dict[str, float]:
    """``{side:shape:model:seconds: usd}`` for the six priced cells: three beat shapes (the workers seam's
    ``pass_anchored`` x ``beat_anchored``, #3280 round 1) with the fal key bound or not."""
    cells = {}
    for line in stderr.splitlines():
        for shape, model, _route, secs, usd in re.findall(_SHAPE_RE, line):
            cells[f"{'fal' if 'fal bound (SERVING)' in line else 'nofal'}:{shape}:{model}:{secs}"] = float(usd)
    assert len(cells) == 6, f"expected 6 priced clip cells, got {cells}\n{stderr}"
    return cells


def _still_rows(stderr: str):
    m = re.search(r"stills: \d+ enabled IMAGE rows, (\S+) \$([\d.]+) x1 \.\. (\S+) \$([\d.]+) x2", stderr)
    assert m, stderr
    return float(m.group(2)), float(m.group(4))


def test_the_estimate_moves_when_the_order_moves(harness, workers_src):
    """Stopping the stills purchase moves the estimate. What it moves to is the producer's grant for the clips-only
    body: no paid still on a tree where a purchase replaces the plan, the plan's stills where it is a floor under it."""
    on = harness.run("--dry-run", "--motion-clips", "1", env={"WORKERS_SRC": workers_src})
    off = harness.run("--dry-run", "--motion-clips", "1", "--paid-stills", "off", env={"WORKERS_SRC": workers_src})
    assert on.returncode == 0 and off.returncode == 0, (on.stderr, off.stderr)
    off_body = json.loads(off.stdout)
    assert off_body["visual_options"] == {"real_images": False, "max_images": 0, "motion_clips": 1}
    assert _est(on.stderr) != _est(off.stderr), "the estimate did not move when the body stopped buying stills"
    assert "paid_stills=" not in off.stderr
    granted = _producer_grant(workers_src, off_body)["stills"]
    if granted:
        assert f"up to {granted} paid still(s) (0 bought) $0-" in _est(off.stderr), _est(off.stderr)
    else:
        assert "paid still" not in _est(off.stderr), _est(off.stderr)
    assert f"up to {_producer_grant(workers_src, json.loads(on.stdout))['stills']} paid still(s)" in _est(on.stderr)


# ---------------------------------------------------------------------------------------------
# The grant, priced (workers #3731 round 1, what-got-worse 1): synthetic quotes, no producer tree
# ---------------------------------------------------------------------------------------------

def _purchase_body(*, tier: str = "medium", clips: int = 1, stills: str = "on") -> dict:
    return verification_job.build_body(topic="t", duration="1.0", tier=tier, style="Explainer", visuals="auto", fmt="",
                                       content_rating="", source_writeup="", language="en-US", motion_clips=clips,
                                       paid_stills=stills)


def _grant(stills: int, clips: int, *, allow_paid: bool = True, cap: float = 0.65, seconds: int = 6):
    return verification_job.ProducerGrant(stills=stills, allow_paid=allow_paid, clips=clips, clip_usd_cap=cap,
                                          clip_seconds=seconds)


#: A synthetic clip quote: the plain cells are cheaper than the anchored ones, the dearest is an 8 s reference clip.
_CLIPS = verification_job.ClipQuote(cells=tuple(
    verification_job.ClipCell(bound, shape, pass_anchored, f"clip-{i}", secs, usd)
    for i, (bound, shape, pass_anchored, secs, usd) in enumerate((
        (True, "plain", False, 6, 0.36), (True, "anchored", True, 6, 0.40),
        (True, "plain-beat-of-anchored-pass", True, 6, 0.40), (False, "plain", False, 6, 0.18),
        (False, "anchored", True, 8, 0.64), (False, "plain-beat-of-anchored-pass", True, 6, 0.48)))),
    cap_usd=0.65, budget_seconds=6)


def test_the_low_end_prices_the_order_and_the_high_end_the_grant():
    """A Studio purchase of 4 stills and 1 clip is granted 12 and the plan's 3: the high end adds the 8 extra stills
    at the dearest row with its regen and the 2 extra clips at the dearest cell; the low end stays the order's."""
    body = _purchase_body()
    raised = verification_job.estimate(body, clips=_CLIPS, images=_IMAGES, grant=_grant(12, 3))
    order = verification_job.estimate(body, clips=_CLIPS, images=_IMAGES, grant=_grant(4, 1))
    assert "up to 3 paid clip(s) (1 bought) $0.36-1.92" in raised.text, raised.text
    assert "up to 12 paid still(s) (4 bought) $0.16-3.22 (a dollar ceiling)" in raised.text, raised.text
    assert "1 paid clip(s) $0.36-0.64" in order.text and "up to 4 paid still(s) $0.16-1.07" in order.text, order.text
    assert raised.low == pytest.approx(order.low)
    assert raised.high - order.high == pytest.approx(2 * 0.64 + 8 * 0.134 * 2)
    assert any(d.startswith("grant: ") and "12 paid still(s) (4 bought)" in d for d in raised.detail), raised.detail


@pytest.mark.parametrize("job_cap,clip_text", [
    (5.00, "up to 3 paid clip(s) (1 bought) $0.36-1.92"),   # the ceiling is above every clip at the dearest cell
    (0.65, "up to 3 paid clip(s) (1 bought) $0.36-0.65"),   # the producer stops the job's clips at $0.65
    (0.30, "up to 3 paid clip(s) (1 bought) $0.36-0.64"),   # never below the clip bought, at the dearest cell
])
def test_the_clip_high_end_stops_at_the_producers_job_ceiling(job_cap, clip_text):
    """The producer refuses a clip that would take the job past ``HeroBudget.total_usd_cap()`` (gate ``job_cap``), so
    3 granted clips at the dearest $0.64 cell are a ceiling only up to it."""
    grant = dataclasses.replace(_grant(12, 3), clip_job_usd_cap=job_cap)
    est = verification_job.estimate(_purchase_body(), clips=_CLIPS, images=_IMAGES, grant=grant)
    assert clip_text in est.text, est.text
    assert any(f"at most ${job_cap:.2f} a job on clips" in d for d in est.detail), est.detail


def test_a_grant_below_the_order_still_prices_the_order():
    """A producer flag this process reads differently from the serving worker (a short's Veo kill-switch) can grant
    nothing here; what the body bought is still priced."""
    body = _purchase_body()
    est = verification_job.estimate(body, clips=_CLIPS, images=_IMAGES, grant=_grant(0, 0, allow_paid=False))
    assert "1 paid clip(s) $0.36-0.64" in est.text and "up to 4 paid still(s)" in est.text, est.text


@pytest.mark.parametrize("allow_paid,stills,clip_hi", [(False, 0, 0.36), (True, 3, 0.64)])
def test_an_anchored_clip_is_reachable_only_where_the_grant_opens_paid_generation(allow_paid, stills, clip_hi):
    body = _purchase_body(stills="off")
    est = verification_job.estimate(body, clips=_CLIPS, images=_IMAGES, grant=_grant(stills, 1, allow_paid=allow_paid))
    assert f"1 paid clip(s) {'$0.36' if clip_hi == 0.36 else '$0.36-0.64'} " in est.text + " ", est.text
    assert ("plate" in est.text) is allow_paid and ("paid still" in est.text) is (stills > 0), est.text
    # Every anchored cell says why it is out of reach where the grant keeps paid generation closed. On a workers tree
    # that opens it for every body the shell can send, this is the only test that reaches the note.
    notes = "\n".join(est.detail).count("(unreachable: no paid stills, so no plate)")
    assert notes == (0 if allow_paid else 4), est.detail   # _CLIPS has four anchored-pass cells


def test_a_purchase_is_never_priced_without_the_producers_grant():
    with pytest.raises(verification_job.PricingUnavailable, match="the producer's grant was not given"):
        verification_job.estimate(_purchase_body(), clips=_CLIPS, images=_IMAGES)


@pytest.mark.parametrize("cap,seconds", [(0.80, 6), (0.65, 8)])
def test_a_clip_on_a_larger_budget_than_the_quote_is_refused(cap, seconds):
    """The clip cells are quoted on the purchase's own budget. If the producer may buy a clip on a dearer or longer
    budget (the plan's, when it is the larger), clips x the quoted cell would under-price it: refuse."""
    with pytest.raises(verification_job.PricingUnavailable, match="larger budget"):
        verification_job.estimate(_purchase_body(), clips=_CLIPS, images=_IMAGES,
                                  grant=_grant(4, 1, cap=cap, seconds=seconds))


def test_the_grant_is_the_largest_over_every_owner_and_both_clip_routes():
    """:func:`producer_grant` asks the producer once per owner shape (each subscription it reads, each plan owner,
    premium on and off) and keeps the largest of each count. Fiction's clips are ``hero_budget``, non-fiction's the
    purchase (``purchased_hero_budget``), and a purchase implies the visuals opt-in. The per-job clip ceiling is the
    largest ``total_usd_cap()`` over the same shapes."""
    from types import SimpleNamespace
    seen: List[dict] = []

    def hero_budget(clips, clip_usd, seconds, total_usd=None):
        """``HeroBudget``'s fields and its ``total_usd_cap()``: ``max_total_usd`` when set, else clip price x count."""
        def total_usd_cap():
            return float(total_usd) if total_usd is not None else float(clip_usd) * int(clips)
        return SimpleNamespace(max_hero_clips_per_job=clips, max_clip_usd=clip_usd, max_seconds=seconds,
                               max_total_usd=total_usd, total_usd_cap=total_usd_cap)

    def policy_for_job(doc):
        seen.append(doc)
        plan = doc["subscription_tier"] == "studio" and doc["user_id"] != "test_user_e2e" and doc["allow_premium"]
        fiction = hero_budget(3 if plan else 1, 0.65, 6, total_usd=1.50 if plan else None)
        bought = hero_budget(1, 0.70, 7)
        return SimpleNamespace(allow_veo_hero=True, hero_budget=fiction, purchased_hero_budget=bought)

    def scene_budget_for(doc, policy, *, opted_in, born_short):
        return SimpleNamespace(granted=12 if opted_in and doc["subscription_tier"] == "studio" else 4,
                               allow_paid=doc["subscription_tier"] == "creator")

    w = {"policy_for_job": policy_for_job, "scene_budget_for": scene_budget_for, "subscriptions": ("creator", "studio"),
         "job_opted_in": lambda doc: doc.get("wants_visuals") is True}
    body = _purchase_body()
    g = verification_job.producer_grant(w, body, short=False)
    assert (g.stills, g.allow_paid, g.clips, g.clip_usd_cap, g.clip_seconds, g.owners) == (12, True, 3, 0.70, 7, 8)
    # The plan's 3 clips are capped at $1.50, under 3 x $0.65: the ceiling is the set cap, not price x count.
    assert g.clip_job_usd_cap == 1.50
    assert {(d["subscription_tier"], d["user_id"], d["allow_premium"]) for d in seen} == {
        (s, o, p) for s in ("creator", "studio") for o in verification_job.PLAN_OWNERS for p in (False, True)}
    assert all(d["visual_options"] == body["visual_options"] and d["wants_visuals"] is True for d in seen)
    assert all(d["inputs"]["duration_min"] == 1.0 and d["quality_tier"] == "medium" for d in seen)


def test_the_job_document_follows_what_the_api_writes():
    """An explicit opt-out drops the purchase (the api's ``visuals_opt_out`` wins), and a born-short carries the
    short format the producer reads."""
    doc = verification_job.producer_job_doc
    out = doc(dict(_purchase_body(), visuals_opt_out=True), subscription="ultimate", owner="user_x", allow_premium=True,
              short=False)
    assert "visual_options" not in out and "wants_visuals" not in out and out["visuals_opt_out"] is True, out
    short = doc(_purchase_body(), subscription="ultimate", owner="user_x", allow_premium=True, short=True)
    assert short["format"] == "short_video" and short["wants_visuals"] is True, short


def test_stills_are_counted_once_alongside_legacy_visuals(harness, workers_src):
    r = harness.run("--dry-run", "--tier", "medium", "--visuals", "--motion-clips", "1",
                    env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    est = _est(r.stderr)
    assert json.loads(r.stdout)["visual_options"]["max_images"] == 4
    assert est.count("paid still(s)") == 1
    assert "visuals (~$0.10-0.50" not in est, "the legacy visuals band double-books the stills visual_options buys"


# ---------------------------------------------------------------------------------------------
# Addition 1: a clip and a still are priced from the live catalog, rows named
# ---------------------------------------------------------------------------------------------

def _catalog_rows(tree_src: str) -> Dict[str, dict]:
    import csv
    path = Path(tree_src).parent / "config" / "model_catalog.csv"
    with path.open() as f:
        return {r["model_id"].strip(): r for r in csv.DictReader(f) if not r["model_id"].startswith("#")}


def _edit_row(text: str, model_id: str, **changes: str) -> str:
    """Rewrite ONE catalog line, parsed and re-serialized by the csv module, every other line
    byte-identical. With ``as_new_id`` the edited copy is APPENDED and the original kept."""
    import csv
    import io
    lines = text.splitlines(keepends=True)
    header = next(csv.reader([lines[0]]))
    as_new = changes.pop("as_new_id", None)
    for i, line in enumerate(lines):
        if line.startswith(f"{model_id},"):
            cells = next(csv.reader([line]))
            for col, value in changes.items():
                cells[header.index(col)] = value
            if as_new:
                cells[header.index("model_id")] = as_new
                cells[header.index("name")] = as_new
            buf = io.StringIO()
            csv.writer(buf, lineterminator="\n").writerow(cells)
            if as_new:
                return "".join(lines).rstrip("\n") + "\n" + buf.getvalue()
            lines[i] = buf.getvalue()
            return "".join(lines)
    raise AssertionError(f"catalog row {model_id} not found: the row this test edits moved")


def test_every_priced_clip_cell_is_a_catalog_row_times_its_seconds(harness, workers_src):
    r = harness.run("--dry-run", "--motion-clips", "2", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    rows = _catalog_rows(workers_src)
    for key, usd in _clip_cells(r.stderr).items():
        _, _, model, secs = key.split(":")
        row = rows[model]
        assert row["unit_description"].strip() == "per second" and row["enabled"].strip() == "true"
        assert abs(float(row["cost_per_unit"]) * int(secs) - usd) < 0.0006, (key, row["cost_per_unit"])
    # The arm's budget is the producer's own constants, read from its policy.py, never a copy.
    policy = (Path(workers_src) / "workers" / "stages" / "visuals" / "policy.py").read_text()
    cap_m = re.search(r"^_MOTION_CLIP_USD_CAP = ([\d.]+)", policy, flags=re.M)
    secs_m = re.search(r"^_MOTION_CLIP_SECONDS = (\d+)", policy, flags=re.M)
    assert cap_m and secs_m, "the producer's purchased-arm constants moved"
    cap, secs = float(cap_m.group(1)), int(secs_m.group(1))
    assert f"purchased arm (cap ${cap:.2f}, {secs}s)" in r.stderr
    assert all(usd <= cap + 1e-9 for usd in _clip_cells(r.stderr).values()), "a purchased clip above the cap"
    assert "priced from WORKERS_SRC=" in r.stderr


def _tree_with_catalog(tmp_path: Path, workers_src: str, edit) -> str:
    """A tree whose src is the real one (symlinked) and whose catalog is an edited copy. The workers
    loaders find the CSV relative to the module path they were imported from."""
    tree = tmp_path / "edited-tree"
    (tree / "config").mkdir(parents=True)
    os.symlink(workers_src, tree / "src")
    text = (Path(workers_src).parent / "config" / "model_catalog.csv").read_text()
    (tree / "config" / "model_catalog.csv").write_text(edit(text))
    return str(tree / "src")


@pytest.mark.parametrize("cell", ["serving", "failover-cheapest"])
def test_a_catalog_price_edit_moves_the_estimate(harness, workers_src, tmp_path, cell):
    """Cut one winning row's catalog price by a cent. Its cell must follow the catalog. The SERVING cell
    (fal bound) is the clip's expected price, so cutting it moves the estimate line; the cheapest no-key
    cell is a failover the serving worker does not take, so cutting it moves its own row only (cost F3:
    the low end used to be the min over all four cells, $0.36 below what the serving worker pays)."""
    base = harness.run("--dry-run", "--motion-clips", "1", env={"WORKERS_SRC": workers_src})
    assert base.returncode == 0, base.stderr
    cells = _clip_cells(base.stderr)
    key = (next(k for k in cells if k.startswith("fal:plain:")) if cell == "serving"
           else min((k for k in cells if k.startswith("nofal:")), key=lambda k: cells[k]))
    model, secs = key.split(":")[2], int(key.split(":")[3])
    old = float(_catalog_rows(workers_src)[model]["cost_per_unit"])
    new = round(old - 0.01, 4)
    assert new > 0
    edited = _tree_with_catalog(tmp_path, workers_src,
                                lambda text: _edit_row(text, model, cost_per_unit=str(new)))
    moved = harness.run("--dry-run", "--motion-clips", "1", env={"WORKERS_SRC": edited})
    assert moved.returncode == 0, moved.stderr
    assert cells[key] == pytest.approx(old * secs, abs=0.0006)
    assert _clip_cells(moved.stderr)[key] == pytest.approx(new * secs, abs=0.0006), \
        "the clip price did not follow the catalog row"
    if cell == "serving":
        assert _est(base.stderr) != _est(moved.stderr), "the estimate's per-clip range ignored the serving cell"
    else:
        assert _est(base.stderr) == _est(moved.stderr), "a failover-only price moved the expected price"


def test_stills_are_priced_from_enabled_unretired_image_rows_only(harness, workers_src, tmp_path):
    import datetime
    today = datetime.date.today().isoformat()
    rows = _catalog_rows(workers_src)
    usable = {m: float(r["cost_per_unit"]) for m, r in rows.items()
              if "IMAGE" in r["task_types"].upper() and r["enabled"].strip() == "true"
              and not (r["eol_date"].strip() and r["eol_date"].strip() <= today)}
    r = harness.run("--dry-run", "--motion-clips", "1", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    lo, hi = _still_rows(r.stderr)
    assert lo == min(usable.values()) and hi == max(usable.values())

    # Copies of a REAL enabled image row, so the producer's parser certainly keeps them, priced far
    # above every usable row, one disabled and one retired. Neither may price a still.
    donor = max(usable, key=lambda m: usable[m])

    def add_rows(text: str) -> str:
        text = _edit_row(text, donor, as_new_id="test-disabled-dear-image", cost_per_unit="0.90", enabled="false")
        return _edit_row(text, donor, as_new_id="test-retired-dear-image", cost_per_unit="0.80",
                         eol_date="2020-01-01")
    edited = _tree_with_catalog(tmp_path, workers_src, add_rows)
    r2 = harness.run("--dry-run", "--motion-clips", "1", env={"WORKERS_SRC": edited})
    assert r2.returncode == 0, r2.stderr
    assert _still_rows(r2.stderr) == (lo, hi), "a disabled or retired row priced a still"
    # Positive control: the same copy ENABLED and unretired does reach the still price.
    live = _tree_with_catalog(tmp_path / "control", workers_src,
                              lambda text: _edit_row(text, donor, as_new_id="test-live-dear-image",
                                                     cost_per_unit="0.70"))
    r3 = harness.run("--dry-run", "--motion-clips", "1", env={"WORKERS_SRC": live})
    assert r3.returncode == 0, r3.stderr
    assert _still_rows(r3.stderr)[1] == 0.70, "the control row never reached the pricer, so this test proves nothing"


def test_the_still_quote_drops_disabled_and_retired_rows_itself():
    """The producer's loader serves rows through the routing cache, whose floor already drops disabled
    and retired rows, so the end-to-end test above cannot tell whether this module filters too. It
    must: when that cache fails, ``iter_model_rows`` falls back to the RAW CSV with every row in it
    (workers ``common/pricing.py``). These rows are that fallback's shape. The helpers mirror the
    producer's ``_truthy`` and ``is_past_eol``; the real ones run in the end-to-end test."""
    rows = {
        "flux-schnell": {"model_id": "flux-schnell", "task_types": "IMAGE", "enabled": "true",
                         "cost_per_unit": 0.003, "unit_description": "per image", "eol_date": ""},
        "pro-image": {"model_id": "pro-image", "task_types": "IMAGE", "enabled": "true",
                      "cost_per_unit": 0.134, "unit_description": "per image", "eol_date": "2099-01-01"},
        "disabled-dear": {"model_id": "disabled-dear", "task_types": "IMAGE", "enabled": "false",
                          "cost_per_unit": 0.90, "unit_description": "per image", "eol_date": ""},
        "retired-dear": {"model_id": "retired-dear", "task_types": "IMAGE", "enabled": "true",
                         "cost_per_unit": 0.80, "unit_description": "per image", "eol_date": "2020-01-01"},
        "megapixel-dear": {"model_id": "megapixel-dear", "task_types": "IMAGE", "enabled": "true",
                           "cost_per_unit": 0.70, "unit_description": "per megapixel", "eol_date": ""},
        "an-llm": {"model_id": "an-llm", "task_types": "LLM", "enabled": "true",
                   "cost_per_unit": 5.0, "unit_description": "per 1M tokens", "eol_date": ""},
    }
    w = {"iter_model_rows": lambda: rows,
         "truthy": lambda v: str(v).strip().lower() in {"true", "1", "yes"},
         "is_past_eol": lambda row: bool(row.get("eol_date")) and row["eol_date"] <= "2026-10-08",
         "relimage_usd": 0.039, "relimage_cap": lambda n, paid: min(4, n) if paid else 0, "plate_budget": 4,
         "regens": 1}   # the producer's SCENE_VERIFY_REGENS_PER_BEAT, which `_workers()` reads
    quote = verification_job.quote_paid_images(w)
    assert quote.cheapest == ("flux-schnell", 0.003)
    assert quote.dearest == ("pro-image", 0.134), "a disabled, retired or non-per-image row priced a still"
    assert quote.high == pytest.approx(0.268)


def test_a_purchase_it_cannot_price_is_refused_before_anything_is_sent(harness, tmp_path):
    empty = tmp_path / "no-workers" / "src"
    empty.mkdir(parents=True)
    harness.fresh_ack()
    r = harness.run("--motion-clips", "1", env={"WORKERS_SRC": str(empty)})
    assert r.returncode == 1 and "Refusing" in r.stderr, r.stderr
    assert r.stdout == "" and harness.calls() == []


def test_without_workers_src_the_script_prices_from_an_origin_main_archive_and_cleans_up(harness):
    """Both arms of the dependency on the workers seam PR: once origin/main carries it the archive prices;
    until then the script REFUSES and names the dependency. Either way the temporary tree is removed."""
    repo = _workers_repo()
    if repo is None:
        pytest.skip("no kitesforu-workers checkout: SKIPPED, not passed")
    main_sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "origin/main^{commit}"],
                              check=True, capture_output=True, text=True).stdout.strip()
    has_seam = subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{main_sha}:{SEAM}"],
                              capture_output=True).returncode == 0
    r = harness.run("--dry-run", "--motion-clips", "1", env={"KFU_WORKERS_REPO": str(repo)})
    if has_seam:
        assert r.returncode == 0, r.stderr
        assert re.search(r"priced from kitesforu-workers origin/main [0-9a-f]{12} \(\d{4}-\d\d-\d\d\)", r.stderr)
    else:
        assert r.returncode == 1 and "predates the quote seam" in r.stderr, r.stderr
        assert r.stdout == "" and harness.calls() == []
    assert not list(harness.root.glob("kfu-verify-workers.*")), "the temporary workers tree was left behind"


# ---------------------------------------------------------------------------------------------
# FIX NOW (pinned at 9d334fc): the money flag fails CLOSED
# ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["false", "0", "", "no", "none", "of", " off"])
def test_a_misspelled_paid_stills_value_is_refused(harness, value):
    r = harness.run("--dry-run", "--motion-clips", "1", "--paid-stills", value)
    assert r.returncode == 1 and "must be 'on' or 'off'" in r.stderr, (value, r.stderr)
    assert r.stdout == ""


def test_paid_stills_without_clips_is_refused(harness):
    r = harness.run("--dry-run", "--paid-stills", "off")
    assert r.returncode == 1 and "only applies with --motion-clips" in r.stderr


def test_paid_stills_alone_require_the_ack():
    body = {"quality_tier": "low", "duration_min": 0.167,
            "visual_options": {"real_images": True, "max_images": 3, "motion_clips": 0}}
    needs_ack, reason = verification_job.ack_decision(body)
    assert needs_ack and reason == "paid_stills=3 "


def test_a_t3_body_needs_no_ack():
    assert verification_job.ack_decision(json.loads(EXPECTED_DEFAULT_BODY)) == (False, "")


# ---------------------------------------------------------------------------------------------
# FIX NOW: the wait
# ---------------------------------------------------------------------------------------------

def test_a_transport_failure_is_a_probe_failure_not_the_end_of_the_wait(harness):
    harness.statuses([snap("running"), "EXIT28", snap("completed")])
    r = harness.run("--wait")
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert "probe failure 1/3" in r.stdout and "transport failure" in r.stdout
    assert "Final status: completed" in r.stdout


def test_three_unreadable_probes_abort_with_exit_9_which_says_the_job_exists(harness):
    """3 used to mean both "ACK needed, nothing sent" and this: a caller that retried on 3 could buy the job
    twice (#175 round-5 code critic F3)."""
    harness.statuses(["EXIT28", "EXIT7", "<html>502</html>"])
    r = harness.run("--wait")
    assert r.returncode == 9 and "ABORTING" in r.stderr
    assert "job_test_1 WAS created" in r.stderr and "do not re-run" in r.stderr


@pytest.mark.parametrize("status,what", [("needs_review", "held for human review"),
                                         ("failed_qa", "failed the automatic QA gate"),
                                         ("completed", "finished")])
def test_a_finished_episode_is_terminal_and_gradeable(harness, status, what):
    harness.statuses([snap("running"), snap(status)])
    r = harness.run("--wait")
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert f"Final status: {status} — finished" in r.stdout and what in r.stdout
    assert harness.gets() == 2


@pytest.mark.parametrize("status", ["cancelled", "failed"])
def test_an_ended_job_is_exit_5_and_never_invites_grading(harness, status):
    harness.statuses([snap("running"), snap(status)])
    r = harness.run("--wait")
    assert r.returncode == 5, (r.returncode, r.stdout, r.stderr)
    assert "nothing to grade" in r.stderr and "Grade it" not in r.stdout


def test_a_last_unreadable_probe_does_not_erase_the_last_status_read(harness):
    """119 good reads, then an unreadable probe on the last allowed poll. The job was last READ as
    running; it used to report "never read a status" (#175 round-2 code critic D7)."""
    harness.statuses([snap("running")] * 119 + ["<html>502</html>"])
    r = harness.run("--wait")
    assert r.returncode == 4, (r.returncode, r.stderr[-300:])
    assert "last read as 'running'" in r.stderr and "never read a status" not in r.stderr


def test_running_out_of_time_is_exit_4_not_a_result(harness):
    harness.statuses([snap("running")])
    r = harness.run("--wait")
    assert r.returncode == 4 and "NOT a result" in r.stderr
    assert harness.gets() == 1800 // 15, "the audio-only wait is bounded at its own budget"


def test_the_reported_elapsed_is_wall_clock(harness):
    harness.statuses([snap("running"), snap("completed")])
    started = time.monotonic()
    r = harness.run("--wait", env={"STUB_GET_DELAY": "1.1"})
    wall = time.monotonic() - started
    assert r.returncode == 0, r.stderr
    m = re.search(r"after waiting (\d+)s\.", r.stdout)
    assert m, r.stdout
    assert 2 <= int(m.group(1)) <= wall + 1, "the elapsed time is not the wall clock (2 probes x 1.1 s, sleeps stubbed)"


def test_a_visuals_job_is_gradeable_only_once_its_video_is_ready_and_its_clips_settled(harness, workers_src):
    harness.fresh_ack()
    harness.statuses([
        snap("queued", visual_options=PAID_VO),                                   # the read-back
        snap("running", wants_visuals=True),
        snap("completed", wants_visuals=True, visual_status="done", video_status="rendering"),
        # Three reads of the SAME ready array, each re-signed as the api re-signs every read.
        *[snap("completed", wants_visuals=True, video=True, video_status="ready", hero=1, signed=True)
          for _ in range(3)],
    ])
    r = harness.run("--motion-clips", "2", "--wait", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    # 1 read-back + running + rendering + three reads of the ready video, 60 s apart: the clip array must
    # hold still for the settled_clips window (120 s) before a clip is counted. Every read re-signs the
    # poster URL, and the fingerprint must not mistake a signature for a change (a fingerprint that did
    # would restart the window on each read and take two more).
    assert harness.gets() == 6, "the wait stopped before the clip array had settled"
    assert "Only 1 of 2 PURCHASED clip(s)" in r.stderr
    sleeps = [c[1] for c in harness.calls("sleep")]
    assert sleeps[-1] == "60", "once the audio is done the wait should poll once a minute"


def test_a_visuals_job_whose_video_never_comes_times_out_as_not_a_result(harness, workers_src):
    """No ladder, no URL, no skip reason: the video is pending, so the wait runs to the purchased budget
    (10800 s): one 15 s poll before the audio, then 60 s polls, never starting one past the budget."""
    harness.fresh_ack()
    harness.statuses([snap("queued", visual_options=PAID_VO),
                      snap("completed", wants_visuals=True, visual_status="done")])
    r = harness.run("--motion-clips", "2", "--wait", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 4, (r.returncode, r.stderr)
    assert "finished its audio" in r.stderr and "video is not ready to grade: pending" in r.stderr
    assert harness.gets() - 1 == 1 + (10800 - 15) // 60, "the purchased wait is bounded at its own budget"


def test_the_visuals_budget_follows_wants_visuals_not_motion_clips(harness):
    """A `--visuals` T4 that buys no clips is a visuals job too. Its video arrives at poll 125, past
    the audio-only bound of 120 polls, and the wait must still be there for it (#175 round-2 cost
    NIT-2: the bound was sized on --motion-clips, so this job got the audio-only bound)."""
    harness.fresh_ack()
    harness.statuses([snap("queued", quality_tier="medium")]
                     + [snap("running", wants_visuals=True)] * 124
                     + [snap("completed", wants_visuals=True, visual_status="done", video=True)])
    r = harness.run("--tier", "medium", "--visuals", "--wait")
    assert r.returncode == 0, (r.returncode, r.stderr[-400:])
    assert harness.gets() == 1 + 125 + 2, "125 polls to the video, then two more for the settle window"


def test_failed_visuals_on_a_visuals_job_is_exit_5(harness, workers_src):
    harness.fresh_ack()
    harness.statuses([snap("queued", visual_options=PAID_VO),
                      snap("completed", wants_visuals=True, visual_status="failed")])
    r = harness.run("--motion-clips", "2", "--wait", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 5 and "NO VIDEO is coming: failed, visual.status=failed" in r.stderr
    assert harness.gets() == 1 + 2, "confirmed on a second read a poll apart, not waited out"


# ---------------------------------------------------------------------------------------------
# Addition 2: the free-tier clamp is read back
# ---------------------------------------------------------------------------------------------

def test_a_purchase_the_api_did_not_store_fails_loudly(harness, workers_src):
    harness.fresh_ack()
    harness.statuses([snap("queued")])   # a free subscription: visual_options dropped
    r = harness.run("--motion-clips", "2", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 6, (r.returncode, r.stderr)
    assert "visual_options.motion_clips: requested 2, stored 0" in r.stderr
    assert "visual_options.max_images: requested 3, stored 0" in r.stderr
    assert "job_id=job_test_1" in r.stdout, "the operator must be told the job WAS created"


def test_a_clamped_quality_tier_fails_loudly(harness):
    harness.fresh_ack()
    harness.statuses([snap("queued", quality_tier="medium")])
    r = harness.run("--tier", "high")
    assert r.returncode == 6 and 'quality_tier: requested high, stored "medium"' in r.stderr


def test_a_purchase_the_api_stored_whole_passes_the_read_back(harness, workers_src):
    harness.fresh_ack()
    harness.statuses([snap("queued", visual_options=PAID_VO)])
    r = harness.run("--motion-clips", "2", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, (r.returncode, r.stderr)
    assert "read back: the api stored the requested" in r.stderr


def test_an_unreadable_read_back_is_exit_7_and_says_the_job_exists(harness, workers_src):
    harness.fresh_ack()
    harness.statuses(["EXIT28", '{"detail": "Invalid authentication credentials"}', "EXIT7"])
    r = harness.run("--motion-clips", "2", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 7 and "WAS created" in r.stderr


def test_a_t3_run_does_no_read_back(harness):
    harness.statuses([snap("queued")])
    r = harness.run()
    assert r.returncode == 0 and harness.gets() == 0


# ---------------------------------------------------------------------------------------------
# The rehearsal is the request
# ---------------------------------------------------------------------------------------------

def test_the_dry_run_prints_the_headers_curl_sends_in_the_same_order(harness):
    obo = ("--on-behalf-of", "user_abc123", "--on-behalf-of-email", "ops team@example.com")
    dry = harness.run("--dry-run", *obo)
    assert dry.returncode == 0, dry.stderr
    printed = re.findall(r"^  -H '(.*)'$", dry.stderr, flags=re.M)
    sent = harness.run(*obo)
    assert sent.returncode == 0, sent.stderr
    post = [c for c in harness.calls("curl") if "POST" in c][0]
    curl_headers = [post[i + 1] for i, a in enumerate(post) if a == "-H"]
    assert [h.split(":")[0] for h in printed] == [h.split(":")[0] for h in curl_headers]
    assert printed[0] == "Authorization: Bearer <TEST_API_KEY redacted>"
    assert printed[1:] == curl_headers[1:]
    assert json.loads(dry.stdout) == json.loads(post[post.index("-d") + 1])


def test_an_email_owner_is_rejected_before_any_owner_line_reassures_about_it(harness):
    r = harness.run("--dry-run", "--on-behalf-of", "founder@example.com")
    assert r.returncode == 2 and "expects a CLERK USER ID" in r.stderr
    assert "OWNER: founder@example.com" not in r.stderr, "the rehearsal reassured about a value it then rejected"


def test_a_non_numeric_duration_is_refused_up_front(harness):
    r = harness.run("--dry-run", "--duration", "abc", "--motion-clips", "1")
    assert r.returncode == 1 and "--duration must be a number" in r.stderr
    assert "0s episode" not in r.stderr and r.stdout == ""


def test_a_post_transport_failure_says_the_job_may_exist(harness):
    r = harness.run(env={"STUB_POST_EXIT": "28"})
    assert r.returncode == 8 and "MAY have been created" in r.stderr and "timed out" in r.stderr


def test_the_dry_run_sends_nothing_and_the_sending_path_is_the_control(harness, workers_src):
    for args in (("--dry-run",), ("--dry-run", "--motion-clips", "3", "--tier", "high"),
                 ("--dry-run", "--on-behalf-of", "user_x", "--short", "--duration", "1.0")):
        r = harness.run(*args, env={"WORKERS_SRC": workers_src})
        assert r.returncode == 0, r.stderr
    assert harness.calls() == [], "a dry run invoked curl, gcloud, wget, nc or sleep"
    harness.run()   # positive control: the same stubs DO record a sending run
    assert len([c for c in harness.calls("curl") if "POST" in c]) == 1


# ---------------------------------------------------------------------------------------------
# --help and the clip warning
# ---------------------------------------------------------------------------------------------

def test_help_documents_what_the_script_does(harness):
    r = harness.run("--help")
    assert r.returncode == 0
    lines = r.stdout.splitlines()
    assert not lines[0].startswith("#!"), "the shebang is not help"
    text = r.stdout
    for needle in ("--paid-stills", "--on-behalf-of", "--dry-run", "Exit codes", "A JOB MAY EXIST", "Auth:",
                   "03-money.md", "KFU_WORKERS_PYTHON"):
        assert needle in text, needle
    for cited_by in (SCRIPT, QA / "src" / "kitesforu_qa" / "cli.py"):
        assert "test-cost-ladder.md" not in cited_by.read_text(), f"{cited_by.name} cites a rules file that does not exist"
    caveat = next(i for i, line in enumerate(lines) if "short-form craft" in line)
    assert "--short" in lines[caveat - 1], "the short-form caveat is attached to the wrong example"


@pytest.mark.parametrize("clips,duration,stills,warns", [
    ("1", "0.167", "on", True), ("1", "0.3", "on", False), ("2", "0.3", "on", True), ("3", "2.0", "on", False),
    # exactly half (6 s of 12 s) does not warn: the boundary is "more than half" (critic F4 X8). Clips only: where
    # the grant keeps paid generation closed no anchored cell is reachable and the longest clip is the plain 6 s one;
    # where it opens it (workers #3731), the 8 s anchored clip is, and it warns ("grant").
    ("1", "0.2", "off", "grant"),
    # the same episode WITH stills: an anchored no-key cell is an 8 s Veo reference clip, more than half of 12 s
    # (workers #3280 round-1 design D6: the warning used the budget's 6 s)
    ("1", "0.2", "on", True),
])
def test_the_clip_warning_fires_when_clips_cover_over_half_the_episode(harness, workers_src, clips, duration, stills,
                                                                       warns):
    r = harness.run("--dry-run", "--motion-clips", clips, "--duration", duration, "--paid-stills", stills,
                    env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    if warns == "grant":
        warns = _producer_grant(workers_src, json.loads(r.stdout))["allow_paid"]
    assert ("more than half of it" in r.stderr) is warns, r.stderr


def test_the_clip_warning_counts_the_clips_the_producer_may_make():
    """The warning counts what the estimate prices: a body that bought 1 clip and is granted the plan's 3 can get
    24 s of video in an 18 s episode, though its own clip alone is under half of it."""
    body = dict(_purchase_body(clips=1), duration_min=0.3)
    assert verification_job.clip_coverage_warning(body, 8, 1) == []
    warning = verification_job.clip_coverage_warning(body, 8, 3)
    assert warning and warning[0] == ("⚠️  up to 3 clip(s) (1 bought) is ~24s of video for a 18s episode: more than "
                                      "half of it."), warning


def test_the_clip_warning_fires_on_the_clips_a_story_is_granted(harness, workers_src):
    """An ultra story that buys 1 clip is granted the plan's clips on a workers tree that raises a purchase to the plan
    (workers #3731), and those clips cover more than half of an 18 s episode; where the grant is the order, 1 clip of
    at most 8 s does not."""
    r = harness.run("--dry-run", "--tier", "ultra", "--motion-clips", "1", "--duration", "0.3", "--style", "Story",
                    env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    granted = _producer_grant(workers_src, json.loads(r.stdout))["clips"]
    assert ("more than half of it" in r.stderr) is (granted > 1), (granted, r.stderr)


# ---------------------------------------------------------------------------------------------
# The record the cost round needs
# ---------------------------------------------------------------------------------------------

def test_the_cost_changelog_records_this_change():
    text = (QA / "COST_CHANGELOG.md").read_text()
    sections = text.split("\n## ")[1:]
    first = next((s for s in sections if s.startswith("2026-10-10")), "")   # #175's record, wherever newer ones sit
    assert first, [s[:40] for s in sections[:3]]
    for needle in ("scripts/create_verification_job.sh", "scripts/verification_job.py",
                   "Pricing-page implication", "relimage", "plate", "authors", "up to 360"):
        assert needle in first, needle


def test_the_cost_changelog_records_the_course_mode():
    sections = (QA / "COST_CHANGELOG.md").read_text().split("\n## ")[1:]
    entry = next((s for s in sections if s.startswith("2026-10-28 — the verification job can create the smallest "
                                                      "course")), "")
    assert entry, [s[:40] for s in sections[:3]]
    for needle in ("`--course`", "scripts/create_verification_job.sh", "scripts/verification_job.py", "medium",
                   "quality_tier", "Pricing-page implication"):
        assert needle in entry, needle


# ---------------------------------------------------------------------------------------------
# Round 5: ONE readiness rule for the wait (design D1, latency L1/L2, code critic F1/F2/F5)
# ---------------------------------------------------------------------------------------------

def test_visuals_auto_waits_for_the_video_it_was_run_to_exercise(harness):
    """`--visuals-auto` sends neither visuals key and the workers' $0 default never writes wants_visuals, so
    /status calls the job audio-only. It used to exit 0 "Grade it" while the visuals rendered (critic F1)."""
    harness.statuses([snap("running"),
                      snap("completed", visual_status="done", video_status="rendering"),
                      snap("completed", video=True, video_status="ready", hero=0)])
    r = harness.run("--visuals-auto", "--wait")
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert harness.gets() == 5, "the wait stopped on the audio, before the video it was run for"
    assert "Video ready and its clip array settled" in r.stdout
    # The control: the same reads WITHOUT --visuals-auto stop at the audio, as a T3 run should.
    (harness.root / "control").mkdir()
    plain = Harness(harness.root / "control")
    plain.statuses([snap("running"), snap("completed", visual_status="done", video_status="rendering")])
    r2 = plain.run("--wait")
    assert r2.returncode == 0 and plain.gets() == 2


@pytest.mark.parametrize("shape,reason", [
    # af9bd9da / f27d31ee in the 2026-10-10 census: the ladder says the assembly died.
    ({"visual_status": "done", "video_status": "failed_assembly", "skip": "assembly_failed"},
     "video_status=failed_assembly"),
    # e2bda0fa: a dead pass's `rendering` beside a by-design audio-only skip, no clips, no video.
    ({"visual_status": "partial", "video_status": "rendering", "skip": "audio_only_no_clips"},
     "video_skip_reason=audio_only_no_clips"),
    # the opt-in gate's own stamp: a run whose undetermined content sent no visuals opt-in
    ({"visual_status": "done", "skip": "fiction_or_undetermined_no_opt_in"},
     "video_skip_reason=fiction_or_undetermined_no_opt_in"),
])
def test_a_video_that_is_not_coming_ends_the_wait_with_exit_5_naming_why(harness, workers_src, shape, reason):
    """The producer's by-design reasons, read through the workers interpreter, end the wait; so does the ladder's
    own terminal stamp."""
    harness.statuses([snap("running", wants_visuals=True), snap("completed", wants_visuals=True, **shape)])
    r = harness.run("--visuals-auto", "--wait", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 5, (r.returncode, r.stderr)
    assert "NO VIDEO is coming" in r.stderr and reason in r.stderr
    assert harness.gets() == 3, "it waited instead of ending on the second agreeing read"


@pytest.mark.parametrize("skip", ["final_audio_pending", "clip_timing_pending"])
def test_a_transient_skip_reason_keeps_the_wait_going(harness, skip):
    """6112065b's shape: `assembling` with a pending reason the worker self-heals from. Not an ending."""
    harness.statuses([snap("completed", wants_visuals=True, video_status="assembling", skip=skip)] * 3
                     + [snap("completed", wants_visuals=True, video=True, video_status="ready")])
    r = harness.run("--visuals-auto", "--wait")
    assert r.returncode == 0, (r.returncode, r.stderr)
    assert harness.gets() == 3 + 3


def test_a_terminal_read_must_be_confirmed_before_it_ends_the_wait(harness):
    """Workers say a retry can flip failed_assembly back to ready, so one read is not an ending."""
    harness.statuses([snap("completed", wants_visuals=True, video_status="failed_assembly"),
                      snap("completed", wants_visuals=True, video=True, video_status="ready")])
    r = harness.run("--visuals-auto", "--wait")
    assert r.returncode == 0, (r.returncode, r.stderr)


def test_the_clip_count_waits_for_the_array_to_hold_still(harness, workers_src):
    """latency L2 / design D1: the array is rewritten after the video exists (one job read 8 -> 7 -> 14 ->
    20 clips with video_status ready). A count from a moving array is a phantom finding."""
    harness.fresh_ack()
    harness.statuses([snap("queued", visual_options=PAID_VO),
                      snap("completed", wants_visuals=True, video=True, video_status="ready", hero=0, salt="a"),
                      snap("completed", wants_visuals=True, video=True, video_status="ready", hero=1, salt="b"),
                      snap("completed", wants_visuals=True, video=True, video_status="ready", hero=2, salt="c")])
    r = harness.run("--motion-clips", "2", "--wait", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, (r.returncode, r.stderr)
    assert "2 delivered hero clip(s)" in r.stdout and "PURCHASED" not in r.stderr, \
        "a count from a moving array reported a shortfall the settled array does not have"
    assert harness.gets() == 1 + 3 + 2


def test_a_cleared_settle_stamp_means_a_pass_is_writing(harness):
    harness.statuses([snap("completed", wants_visuals=True, video=True, video_status="ready", settle="null")] * 4
                     + [snap("completed", wants_visuals=True, video=True, video_status="ready", settle="set")])
    r = harness.run("--visuals-auto", "--wait")
    assert r.returncode == 0, (r.returncode, r.stderr)
    assert harness.gets() == 4 + 3, "a read taken while a pass was writing the array was counted"


def test_a_reclaimed_still_is_not_a_delivered_hero_clip(harness, workers_src):
    """critic F2: degrade_ladder stamps modality=video_hero on a reclaimed STILL. The producer's predicate
    (veo_hero.is_hot_swapped) also needs render_mode=video, so the shortfall is reported."""
    harness.fresh_ack()
    harness.statuses([snap("queued", visual_options=PAID_VO),
                      snap("completed", wants_visuals=True, video=True, video_status="ready", hero=1,
                           stills_as_hero=1)])
    r = harness.run("--motion-clips", "2", "--wait", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, (r.returncode, r.stderr)
    assert "Only 1 of 2 PURCHASED clip(s)" in r.stderr


@pytest.mark.parametrize("top_level", [True, False])
def test_the_video_is_found_in_the_compartment_or_at_the_top_level(top_level):
    """critic F4 X4: a ladderless doc whose video URL is only in visual.video_url is ready too."""
    body = json.loads(snap("completed", wants_visuals=True, video=True, top_level_video=top_level))
    fields = verification_job.status_fields(body, expect_video=True)
    assert fields[2] == "ready", fields


def test_a_url_signature_is_not_a_change_in_the_clip_array():
    a = json.loads(snap("completed", video=True, video_status="ready", hero=1, signed=True))
    b = json.loads(snap("completed", video=True, video_status="ready", hero=1, signed=True))
    assert a["visual"]["clips"][0]["asset_uri"] != b["visual"]["clips"][0]["asset_uri"], "control: re-signed"
    assert verification_job.status_fields(a, expect_video=True)[5] == verification_job.status_fields(b, expect_video=True)[5]
    c = json.loads(snap("completed", video=True, video_status="ready", hero=1, signed=True, salt="moved"))
    assert verification_job.status_fields(c, expect_video=True)[5] != verification_job.status_fields(a, expect_video=True)[5]


def test_the_wait_never_starts_a_poll_that_ends_past_its_budget(harness):
    """latency N2: the bound was checked before sleep + probe, so the real ceiling was budget - 1 +
    interval + probe timeout. The printed budget is now the ceiling: sleep plus probe timeout must fit."""
    harness.statuses([snap("running")])
    r = harness.run("--wait")
    assert r.returncode == 4
    sleeps = [int(c[1]) for c in harness.calls("sleep")]
    assert sum(sleeps) <= 1800 and len(sleeps) == 1800 // 15
    # N3: the elapsed time is labelled as time WAITED (it starts after the POST and the read-back), never
    # as the job's age, which the budgets' census figures measure.
    assert re.search(r"\(waited \d+s\)", r.stdout) and "TIMED OUT after waiting" in r.stderr


# ---------------------------------------------------------------------------------------------
# Round 5: exit codes cannot let a retry buy a job twice (code critic F3, latency L3)
# ---------------------------------------------------------------------------------------------

def test_the_post_is_bounded_in_time(harness):
    r = harness.run()
    assert r.returncode == 0, r.stderr
    post = [c for c in harness.calls("curl") if "POST" in c][0]
    assert "--connect-timeout" in post and "--max-time" in post


@pytest.mark.parametrize("http,body,rc,needle", [
    ("422", '{"detail": "validation"}', 1, "REJECTED the request (HTTP 422) before creating a job"),
    ("402", '{"detail": {"error_code": "trial_exhausted"}}', 1, "nothing was charged"),
    ("500", '{"detail": "boom"}', 8, "The job MAY have been created"),
    ("504", "<html>gateway timeout</html>", 8, "Check the owner's library before re-running"),
    ("200", "{}", 8, "No job id in the api's reply (HTTP 200)"),
])
def test_a_post_without_a_job_id_says_whether_a_job_may_exist(harness, http, body, rc, needle):
    r = harness.run(env={"STUB_POST_HTTP": http, "STUB_POST_RESPONSE": body})
    assert r.returncode == rc and needle in r.stderr, (r.returncode, r.stderr)


@pytest.mark.parametrize("code", [1, 2, 3])
def test_an_unexpected_stop_after_the_job_exists_is_exit_8_and_names_it(harness, code):
    """#175 round-6 critic F1. Every path after the POST names the job AND exits in the "a job MAY exist" class.
    The trap used to `return 0`, so the failing command's own code survived: a `sleep` that exits 1, 2 or 3 read
    as "NOTHING WAS CREATED" to a caller keying on the classes, and it retried. Round 5's pin used 42, the one
    code that overlaps no class, so it could not see this."""
    harness._stub("sleep", f'#!/bin/bash\necho "sleep $*" >> "$STUB_LOG"\nexit {code}\n')
    harness.statuses([snap("running")])
    r = harness.run("--wait")
    assert r.returncode == 8, (r.returncode, r.stderr)
    assert f"Stopped (exit {code}): job job_test_1 WAS created. Do not re-run to retry it" in r.stderr


def test_nothing_sent_and_job_exists_never_share_an_exit_code(harness):
    harness.statuses([snap("running")])
    ack = harness.run("--tier", "high")                       # ACK needed: nothing was sent
    assert ack.returncode == 3 and harness.calls("curl") == []
    harness.statuses(["EXIT28"] * 3)
    lost = harness.run("--wait")                              # created, then unreadable
    assert lost.returncode == 9 and lost.returncode != ack.returncode


# ---------------------------------------------------------------------------------------------
# Round 5: the estimate bounds what one plan can buy, at the serving cell (cost F1-F3, NIT-1)
# ---------------------------------------------------------------------------------------------

def test_the_serving_cell_is_a_fal_row(harness, workers_src):
    """critic F4 X1: the "fal bound" row is the serving worker's. A quote that never set the dummy key would
    print the no-key Veo rows there; the provider column says which transport a row rides."""
    r = harness.run("--dry-run", "--motion-clips", "2", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    rows = _catalog_rows(workers_src)
    for key in _clip_cells(r.stderr):
        side, _, model, _ = key.split(":")
        provider = rows[model]["provider"].strip().lower()
        assert ("fal" in provider) is (side == "fal"), (key, provider)


def test_a_plate_and_an_anchored_clip_are_priced_only_where_the_grant_opens_paid_generation(harness, workers_src):
    """A clips-only purchase: where the producer keeps paid generation closed, no plate, no still and no anchored clip
    is priced; where it opens it (the plan's stills kept under the purchase, workers #3731), all three are."""
    r = harness.run("--dry-run", "--motion-clips", "2", "--paid-stills", "off", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    est = _est(r.stderr)
    grant = _producer_grant(workers_src, json.loads(r.stdout))
    cells = _clip_cells(r.stderr)
    plain_hi = max(v for k, v in cells.items() if ":plain:" in k)
    m = re.search(_CLIP_TERM, est)
    assert m, est
    if grant["allow_paid"]:
        assert "unreachable" not in r.stderr and "character plate" in est and "paid still" in est, est
        assert abs(float(m.group(4) or m.group(3)) - grant["clips"] * max(cells.values())) < 0.006, est
    else:
        assert "plate" not in est and "relimage" not in est and "paid still" not in est
        assert "(unreachable: no paid stills, so no plate)" in r.stderr
        assert abs(float(m.group(4) or m.group(3)) - 2 * plain_hi) < 0.006, \
            "an unreachable anchored cell set the ceiling"


def test_the_quote_never_reads_a_sheet_catalog(tmp_path, monkeypatch):
    """critic F4 X6: with MODEL_CATALOG_SHEET_ID set the workers loader reads Google Sheets (a network call, and
    possibly a different catalog from the CSV the serving worker reads). The quote clears it before importing.

    Pinned where the guard ACTS. The end-to-end form (a bogus id, then compare the estimates) cannot fail: the
    loader falls back to the CSV on any Sheets error, so a reverted guard prices the same (round-5 sabotage Q23
    stayed green on it)."""
    (tmp_path / "workers").mkdir()                     # a tree that gets past the first check, then refuses
    # `_workers` puts the tree on sys.path, as the plan subprocess needs. Restore it, or this empty `workers`
    # namespace package shadows the real one for every later test in the process (it turned 23 skipped
    # mirror tests into failures in the full suite).
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("MODEL_CATALOG_SHEET_ID", "bogus-sheet-never-read")
    with pytest.raises(verification_job.PricingUnavailable, match="predates the quote seam"):
        verification_job._workers(str(tmp_path))
    # Read into a local first: pytest explains a failing assert by printing every object in it, and
    # os.environ there would print the whole environment.
    sheet_id = os.environ.get("MODEL_CATALOG_SHEET_ID")
    assert sheet_id is None, "MODEL_CATALOG_SHEET_ID survived the quote's import"


@pytest.mark.parametrize("args,needle", [
    # #175 round-6 claims 1: the scaled band ($0.15 at 1 min) sat below the census tail ($0.298, 31 low 1-min
    # jobs), so the high end is the tail and says where it came from.
    (("--duration", "1.0"), "audio ~$0.025-0.30 (band $0.025-0.15 ($0.025 measured at 10 s; x6.0 for 1 min); "
                            "the high end is the census tail, the costliest of 31 low jobs at 1 min: $0.298"),
    (("--tier", "medium", "--duration", "1.0"), "audio ~$0.15-0.51 (band $0.15 (per episode; no duration basis "
                                                "recorded, so NOT scaled to 1 min); the high end is the census tail, "
                                                "the costliest of 13 medium jobs at 1 min: $0.508)"),
    # a duration the census never measured falls back to the tier's costliest job of any length
    (("--duration", "3.0"), "audio ~$0.025-0.45 ($0.025 measured at 10 s; x18.0 for 3 min)"),
])
def test_the_audio_band_follows_the_duration_where_its_basis_is_known(harness, workers_src, args, needle):
    r = harness.run("--dry-run", "--motion-clips", "1", *args, env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    assert needle in _est(r.stderr), _est(r.stderr)


def test_a_born_short_purchase_names_the_paid_sites_it_does_not_bound(harness, workers_src):
    """A born-short also reaches short_photoreal and concrete_referent_images, which one plan's terms do not
    bound. The line names them, once, as a term of its own."""
    r = harness.run("--dry-run", "--short", "--duration", "1.0", "--motion-clips", "1", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    est = _est(r.stderr)
    assert est.count(" + born-short photoreal/referent stills NOT BOUNDED here") == 1 and "+ +" not in est, est
    plain = harness.run("--dry-run", "--duration", "1.0", "--motion-clips", "1", env={"WORKERS_SRC": workers_src})
    assert "born-short" not in _est(plain.stderr)


def test_visuals_auto_prices_the_authors_it_runs():
    """--visuals-auto lets the visuals pass author diagrams (LLM calls), so its estimate says so; the T3
    default opts out of visuals and does not."""
    auto = verification_job.estimate(verification_job.build_body(
        topic="t", duration="0.167", tier="low", style="Explainer", visuals="auto", fmt="", content_rating="",
        source_writeup="", language="en-US", motion_clips=0, paid_stills="on"))
    # The audio high end at 10 s is the census tail of low 10 s jobs ($0.165 over 194), not the T3 job's $0.025
    # (#175 round-6 claims 1: 4 of 194 such jobs booked an architect stage).
    assert "visuals authors ~$0-0.15" in auto.text and auto.high == pytest.approx(0.165 + 0.152)
    t3 = verification_job.estimate(json.loads(EXPECTED_DEFAULT_BODY))
    assert t3.text.startswith("~$0.025-0.17 (band $0.025; the high end is the census tail, the costliest of 194 "
                              "low jobs at 0.167 min: $0.165"), t3.text
    assert (t3.low, t3.high) == pytest.approx((0.025, 0.165))


# ---------------------------------------------------------------------------------------------
# Round 5: the producer is imported under the producer's interpreter (design D3), and the read-back retries
# ---------------------------------------------------------------------------------------------

def test_a_missing_workers_interpreter_is_a_clear_refusal(harness, workers_src):
    harness.fresh_ack()
    r = harness.run("--motion-clips", "1", env={"WORKERS_SRC": workers_src, "KFU_WORKERS_PYTHON": "/nonexistent/python"})
    assert r.returncode == 1 and "workers interpreter '/nonexistent/python' is missing" in r.stderr
    assert r.stdout == "" and harness.calls("curl") == []


def test_a_bare_path_still_prices_through_the_workers_interpreter(harness, workers_src):
    """design D3: `env -i PATH=/usr/bin:/bin` used to refuse every purchase (No module named 'google')."""
    if not _workers_python():
        pytest.skip("no kitesforu-workers venv: SKIPPED, not passed")
    r = harness.run("--dry-run", "--motion-clips", "1",
                    env={"WORKERS_SRC": workers_src, "PATH": f"{harness.bin}:/usr/bin:/bin"})
    assert r.returncode == 0, r.stderr
    assert "paid clip(s)" in _est(r.stderr)


def test_the_read_back_retries_a_failed_read(harness, workers_src):
    """critic F4 X5: no sequence exercised a read-back that fails and then succeeds."""
    harness.fresh_ack()
    harness.statuses(["EXIT28", snap("queued", visual_options=PAID_VO)])
    r = harness.run("--motion-clips", "2", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, (r.returncode, r.stderr)
    assert harness.gets() == 2 and "read back: the api stored the requested" in r.stderr


# ---------------------------------------------------------------------------------------------
# Round 6: only the producer's by-design reasons end a wait (design D1, latency L6-1, critic F2)
# ---------------------------------------------------------------------------------------------

_LIVE_LEASE = {"owner": "pass-2", "expires_at_ms": 32503680000000}   # year 3000: unexpired at any clock here


def test_a_retry_over_a_failed_assembly_is_waited_out_not_called_terminal(harness, workers_src):
    """The lenses' own sequence. The first mux fails (``failed_assembly``); the watchdog's retry claims the stage
    (``rendering``, the stale ``assembly_failed`` kept, a live lease, the stamp cleared), muxes (``assembling``)
    and delivers. Round 5 exited 5, "NO VIDEO is coming", on the third read, about two minutes after the audio.
    The producer's reasons are read (WORKERS_SRC), and ``assembly_failed`` is not among them."""
    retry = dict(wants_visuals=True, skip="assembly_failed", settle="null")
    harness.statuses(
        [snap("completed", wants_visuals=True, video_status="failed_assembly", skip="assembly_failed")]
        + [snap("completed", video_status="rendering", visual_extra={"visuals_stage_lease": _LIVE_LEASE}, **retry)] * 3
        + [snap("completed", video_status="assembling", visual_extra={"video_assembly_lease": _LIVE_LEASE},
                **retry)] * 2
        + [snap("completed", wants_visuals=True, video=True, video_status="ready")] * 5)
    r = harness.run("--visuals-auto", "--wait", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, (r.returncode, r.stderr)
    assert "NO VIDEO is coming" not in r.stderr and "Video ready and its clip array settled" in r.stdout
    assert "a video ends the wait early only on the producer's by-design reasons: " in r.stderr
    assert harness.gets() == 1 + 3 + 2 + 3, "the wait ended before the retry delivered, or overran the settle"


def test_without_the_producers_reasons_no_skip_reason_ends_the_wait(harness):
    """A wait that cannot read the producer's names keeps the frontend's rule: it waits (exit 4 at its budget)
    rather than calling anything terminal on a skip reason, and it says so once."""
    harness.statuses([snap("completed", wants_visuals=True, visual_status="partial", video_status="rendering",
                           skip="audio_only_no_clips")])
    r = harness.run("--visuals-auto", "--wait", env={"KFU_WORKERS_PYTHON": "/nonexistent/python"})
    assert r.returncode == 4, (r.returncode, r.stderr)
    assert "the producer's no-video reasons could not be read" in r.stderr and "NO VIDEO" not in r.stderr


def test_the_wait_branches_on_the_modules_verdict_not_its_own(harness):
    """#175 round-6 design D3 / critic F3: the shell used to re-derive `trustworthy` from `phase` and `settle`, so
    the module's rule could change and the wait would not. Break the module's verdict in the harness's COPY of
    the package: the wait must follow it. The control is the same reads on an unbroken copy."""
    reads = [snap("completed", wants_visuals=True, video=True, video_status="ready")]
    harness.statuses(reads)
    ok = harness.run("--visuals-auto", "--wait")
    assert ok.returncode == 0, (ok.returncode, ok.stderr)
    (harness.root / "broken").mkdir()
    broken = Harness(harness.root / "broken")
    module = broken.root / "src" / "kitesforu_qa" / "visual_readiness.py"
    rule = "return phase == PHASE_READY and self.settle_stamp != STAMP_IN_FLIGHT"
    assert module.read_text().count(rule) == 1, "the rule's line moved; this test must follow it"
    module.write_text(module.read_text().replace(rule, "return False"))
    broken.statuses(reads)
    r = broken.run("--visuals-auto", "--wait")
    assert r.returncode == 4, "the wait counted a read the module calls untrustworthy"


def test_status_fields_emits_the_modules_two_verdicts():
    ready = json.loads(snap("completed", wants_visuals=True, video=True, video_status="ready"))
    fields = verification_job.status_fields(ready, expect_video=True)
    assert len(fields) == 9 and fields[7:] == ["no", "yes"], fields
    dead = json.loads(snap("completed", wants_visuals=True, video_status="failed_assembly"))
    assert verification_job.status_fields(dead, expect_video=True)[7:] == ["yes", "no"]
    writing = json.loads(snap("completed", wants_visuals=True, video=True, video_status="ready", settle="null"))
    assert verification_job.status_fields(writing, expect_video=True)[7:] == ["no", "no"]


def test_a_top_level_video_url_alone_is_not_a_video(harness):
    """#175 round-6 design D4: the frontend reads the compartment's own video fields only (`hasComposedVideo`,
    strict). A doc whose only URL is top-level is not ready; the compartment URL is."""
    doc = json.loads(snap("completed", wants_visuals=True, visual_status="done"))
    doc["video_url"] = "https://storage.googleapis.com/b/v.mp4?X-Goog-Signature=abc"
    assert verification_job.status_fields(doc, expect_video=True)[2] == "pending"
    doc["visual"]["video_url"] = doc["video_url"]
    assert verification_job.status_fields(doc, expect_video=True)[2] == "ready", "control"


# ---------------------------------------------------------------------------------------------
# Round 6: an unexplained stop or a signal after the POST is exit 8 (critic F1)
# ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("sig,name", [(signal.SIGTERM, "SIGTERM"), (signal.SIGHUP, "SIGHUP"),
                                      (signal.SIGINT, "SIGINT")])
def test_a_signal_during_the_wait_says_the_job_exists_and_exits_8(harness, sig, name):
    """A --wait ended by a tool timeout or a closed terminal used to end silently: `$?` in the EXIT trap is the
    last command's status, not the signal's. The sleep runs under `wait`, so the signal is acted on at once."""
    harness._stub("sleep", '#!/bin/bash\necho "sleep $*" >> "$STUB_LOG"\nexec /bin/sleep 30\n')
    harness.statuses([snap("running")])
    env = harness.env()
    proc = subprocess.Popen(["/bin/bash", str(harness.script), "--wait"], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.time() + 30
        while not any(c[0] == "sleep" for c in harness.calls()) and time.time() < deadline:
            time.sleep(0.05)
        assert any(c[0] == "sleep" for c in harness.calls()), "the wait never reached its sleep"
        started = time.time()
        proc.send_signal(sig)
        out, err = proc.communicate(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 8, (proc.returncode, err)
    assert time.time() - started < 10, "the signal waited out the sleep"
    assert f"Stopped ({name}): job job_test_1 WAS created. Do not re-run to retry it" in err


# ---------------------------------------------------------------------------------------------
# Round 6: the quote asks every beat shape, on the arm the policy says (design D5, workers #3280 round 1)
# ---------------------------------------------------------------------------------------------

def test_the_plain_beat_of_an_anchored_pass_is_priced_on_that_passs_row(harness, workers_src):
    """Workers #3280 round-1 critic 1: the plain beat of an anchored pass goes out first-frame on the anchored
    pass's row, at the budget's own length. Round 5 could only price it as a plain pass's clip."""
    r = harness.run("--dry-run", "--motion-clips", "2", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    cells = _clip_cells(r.stderr)
    for side in ("fal", "nofal"):
        anchored = next(k for k in cells if k.startswith(f"{side}:anchored:"))
        mixed = next(k for k in cells if k.startswith(f"{side}:plain-beat-of-anchored-pass:"))
        assert anchored.split(":")[2] == mixed.split(":")[2], "the plain beat left the anchored pass's row"
        assert mixed.endswith(":6"), "a first-frame clip is the budget's own 6 s"
    rows = re.findall(_SHAPE_RE, r.stderr)
    assert {route for shape, _, route, _, _ in rows if shape == "plain-beat-of-anchored-pass"} == {"first_frame"}


class _Policy:
    def __init__(self, motion_purchased: bool):
        from types import SimpleNamespace
        self.hero_budget = SimpleNamespace(max_clip_usd=0.65, max_seconds=6)
        self.motion_purchased = motion_purchased


def _fake_producer(quote):
    return {"policy_for_job": lambda body: _Policy(bool((body.get("visual_options") or {}).get("motion_clips"))),
            "video_models": lambda: [object()], "quote_hero_clip": quote, "select_failed": "select_failed",
            "iter_model_rows": lambda: {"m": {"provider": "fal"}}}


def test_the_quote_asks_the_arm_the_policy_built():
    """#175 round-6 design D5: `paid_opt_in` came from a literal True beside the policy object that carries it."""
    from types import SimpleNamespace
    asked = []

    def quote(budget, **kw):
        asked.append(kw)
        return SimpleNamespace(model_id="m", seconds=6, usd=0.36, seed_mode="first_frame", skipped="", detail="")

    verification_job.quote_purchased_clips(_fake_producer(quote), {"visual_options": {"motion_clips": 2}}, aspect="16:9")
    verification_job.quote_purchased_clips(_fake_producer(quote), {"visual_options": {}}, aspect="16:9")
    assert {a["paid_opt_in"] for a in asked[:6]} == {True} and {a["paid_opt_in"] for a in asked[6:]} == {False}
    assert {(a["pass_anchored"], a["beat_anchored"]) for a in asked[:6]} == {(False, False), (True, True), (True, False)}


def test_a_selection_that_raised_is_a_refusal_to_price_never_a_free_clip():
    from types import SimpleNamespace

    def quote(budget, **kw):
        return SimpleNamespace(model_id=None, seconds=0, usd=0.0, seed_mode="", skipped="select_failed",
                               detail="RuntimeError: catalog unreadable")

    with pytest.raises(verification_job.PricingUnavailable, match="catalog unreadable"):
        verification_job.quote_purchased_clips(_fake_producer(quote), {"visual_options": {"motion_clips": 1}},
                                               aspect="16:9")


def test_a_cell_the_pass_refuses_is_zero_and_says_which_gate():
    from types import SimpleNamespace

    def quote(budget, **kw):
        if kw["beat_anchored"]:
            return SimpleNamespace(model_id=None, seconds=0, usd=0.0, seed_mode="", skipped="clip_cap", detail="x")
        return SimpleNamespace(model_id="m", seconds=6, usd=0.36, seed_mode="first_frame", skipped="", detail="")

    q = verification_job.quote_purchased_clips(_fake_producer(quote), {"visual_options": {"motion_clips": 1}},
                                               aspect="16:9")
    refused = [c for c in q.cells if c.shape == "anchored"]
    assert refused and all(c.usd == 0.0 and c.skipped == "clip_cap" for c in refused)
    assert "anchored no clip (clip_cap)" in "\n".join(q.detail(anchors_possible=True))


def test_the_clip_warning_counts_the_longest_clip_a_cell_buys(harness, workers_src):
    """Workers #3280 round-1 design D6: the warning used `budget.max_seconds` (6 s); a no-key anchored cell is a
    Veo reference clip, 8 s. A 15 s episode with one clip: 8 s is more than half, 6 s is not."""
    r = harness.run("--dry-run", "--motion-clips", "1", "--duration", "0.25", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    assert any(k.endswith(":8") for k in _clip_cells(r.stderr)), "control: no 8 s cell on this catalog"
    assert "1 clip(s) is ~8s of video for a 15s episode" in r.stderr, r.stderr


def test_the_still_regen_multiplier_is_the_producers():
    """#175 round-6 cost C1: `regens` was a hand copy (`= 1`) of a renderer literal. It is the producer's
    SCENE_VERIFY_REGENS_PER_BEAT now, with no default here, and the dollar ceiling follows it."""
    fields = {f.name: f for f in dataclasses.fields(verification_job.ImageQuote)}
    assert fields["regens"].default is dataclasses.MISSING, "a default would be a copy of the producer's number"
    q = verification_job.ImageQuote(rows=(("a", 0.039, True), ("b", 0.134, False)), relimage_usd=0.039,
                                    relimage_cap=lambda n, paid: 0, plate_budget=4, regens=2)
    assert q.high == pytest.approx(0.134 * 3)


def test_the_dry_run_names_the_producers_regen_bound(harness, workers_src):
    r = harness.run("--dry-run", "--motion-clips", "1", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    assert "x2 (SCENE_VERIFY_REGENS_PER_BEAT=1). A DOLLAR ceiling at the dearest row, not a render count" in r.stderr


# ---------------------------------------------------------------------------------------------
# --course: the smallest course the api accepts, through the same auth, headers, exit codes and trap
# ---------------------------------------------------------------------------------------------

EXPECTED_COURSE_BODY = (
    '{"topic": "pipeline verification", "total_episodes": 2, "episode_duration_min": 0.167, "style": "Explainer", '
    '"language": "en-US", "quality_tier": "low", "skip_clarifier": true}'
)
#: The shape of the api's CreateCourseResponse (synthetic: this repo is public), with the message
#: create_course_endpoint sends when it kicked curriculum generation (kitesforu-api routes/courses/crud.py).
COURSE_REPLY = ('{"course_id": "course_test_1", "status": "draft", "credits_estimated": 0.0, '
                '"message": "Course created \u2014 curriculum generation started."}')
#: The message it sends when the kick failed open: the course exists, and nothing will run.
COURSE_REPLY_NOT_STARTED = ('{"course_id": "course_test_1", "status": "draft", "credits_estimated": 0.0, '
                            '"message": "Course created successfully. Generate curriculum to proceed."}')
#: A synthetic Clerk user id: a course is refused for any other owner.
OWNER = ("--on-behalf-of", "user_abc123")


def test_the_course_dry_run_prints_the_smallest_course_and_sends_nothing(harness, workers_src):
    r = harness.run("--course", "--dry-run", *OWNER, env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == EXPECTED_COURSE_BODY
    assert "POST http://127.0.0.1:9/v1/courses" in r.stderr
    assert "-H 'Authorization: Bearer <TEST_API_KEY redacted>'" in r.stderr
    assert harness.calls() == [], "a course dry run called a network binary"


#: Run under the workers interpreter, which carries kitesforu_schemas (this repo does not depend on it).
_COURSE_MODEL_PROBE = r'''
import json, sys
import kitesforu_schemas
from kitesforu_schemas import CreateCourseRequest
body = json.loads(sys.stdin.read())
fields = CreateCourseRequest.model_fields
floor = lambda name: next(m.ge for m in fields[name].metadata if getattr(m, "ge", None) is not None)
out = {"version": kitesforu_schemas.__version__, "undeclared": sorted(set(body) - set(fields)),
       "episodes_floor": floor("total_episodes"), "duration_floor": floor("episode_duration_min")}
CreateCourseRequest.model_validate(body)
for name, below in (("total_episodes", out["episodes_floor"] - 1), ("episode_duration_min", out["duration_floor"] - 0.001)):
    try:
        CreateCourseRequest.model_validate({**body, name: below})
        out[name + "_below_floor"] = "accepted"
    except Exception:
        out[name + "_below_floor"] = "rejected"
print(json.dumps(out))
'''


def test_the_course_body_sits_on_the_floors_of_the_apis_own_request_model(harness, workers_src):
    """The api's CreateCourseRequest accepts the body, declares every key it sends (it drops an undeclared key without
    an error), and refuses one episode fewer and a shorter episode. So "the smallest course the api accepts" is the
    model's own bounds, read from it, and not this test's reading of them."""
    py = _workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv to import kitesforu_schemas from (set KFU_WORKERS_PYTHON): "
                    "SKIPPED, not passed")
    body = harness.run("--course", "--dry-run", *OWNER, env={"WORKERS_SRC": workers_src}).stdout
    probe = subprocess.run([py, "-I", "-c", _COURSE_MODEL_PROBE], input=body, capture_output=True, text=True,
                           timeout=120)
    assert probe.returncode == 0, probe.stderr[-2000:]
    got = json.loads(probe.stdout.strip().splitlines()[-1])
    sent = json.loads(body)
    assert got["undeclared"] == [], got
    assert sent["total_episodes"] == got["episodes_floor"] and sent["episode_duration_min"] == got["duration_floor"], got
    assert got["total_episodes_below_floor"] == got["episode_duration_min_below_floor"] == "rejected", got


@pytest.fixture(scope="module")
def course_producer_src(tmp_path_factory) -> str:
    """``src/`` of kitesforu-workers origin/main with ``services/``: the course orchestrator imports its api client
    from there, and the shared ``workers_src`` tree carries ``src/workers`` alone."""
    repo = _workers_repo()
    if repo is None:
        pytest.skip("no kitesforu-workers checkout (set KFU_WORKERS_REPO): SKIPPED, not passed")
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", "origin/main^{commit}"],
                         capture_output=True, text=True).stdout.strip()
    if not sha:
        pytest.skip(f"no origin/main in {repo}: SKIPPED, not passed")
    tree = tmp_path_factory.mktemp("workers-course")
    archive = subprocess.run(["git", "-C", str(repo), "archive", sha, "--", "src/workers", "src/services"],
                             check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(tree)], input=archive, check=True)
    return str(tree / "src")


#: The course doc the api's create_course writes is ``Course(...).model_dump()``, its settings built from the request;
#: the orchestrator's own ``_extract_course_params`` then says what each episode is created with.
_COURSE_ROUTE_PROBE = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from datetime import datetime, timezone
from kitesforu_schemas import Course, CourseSettings, CreateCourseRequest
from workers.stages.course.orchestrator.worker import CourseModuleOrchestratorWorker
req = CreateCourseRequest.model_validate(json.loads(sys.stdin.read()))
now = datetime.now(timezone.utc)
doc = Course(course_id="c", user_id="u", title="t", topic=req.topic, created_at=now, updated_at=now,
             settings=CourseSettings(**{k: getattr(req, k) for k in CourseSettings.model_fields})).model_dump()
unstored = CourseModuleOrchestratorWorker._extract_course_params(None, doc)
# kitesforu-api #911: create_course writes the asked (entitled) tier TOP-LEVEL on the doc, outside the Course model.
stored = CourseModuleOrchestratorWorker._extract_course_params(None, {**doc, "quality_tier": req.quality_tier})
print(json.dumps({"asked": req.quality_tier, "course_declares_quality_tier": "quality_tier" in Course.model_fields,
                  "unstored_episode_tier": unstored["quality_tier"], "stored_episode_tier": stored["quality_tier"],
                  "episode_visuals": [unstored["wants_visuals"], unstored["visuals_opt_out"]]}))
'''


def test_an_episode_runs_at_the_tier_its_course_doc_stores_and_both_are_priced(harness, workers_src,
                                                                                course_producer_src):
    """The orchestrator hands each episode the course doc's top-level tier when the doc stores one (api #911 on) and
    None when it stores none (before it; the api runs None as medium). :func:`course_episode_tiers` prices both,
    because this script cannot see which api revision serves. The orchestrator also sends neither visuals key, which
    is why each episode is priced with its implied paid stills."""
    py = _workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv (set KFU_WORKERS_PYTHON): SKIPPED, not passed")
    body = harness.run("--course", "--dry-run", *OWNER, env={"WORKERS_SRC": workers_src}).stdout
    probe = subprocess.run([py, "-I", "-c", _COURSE_ROUTE_PROBE, course_producer_src], input=body,
                           capture_output=True, text=True, timeout=180)
    assert probe.returncode == 0, probe.stderr[-2000:]
    got = json.loads(probe.stdout.strip().splitlines()[-1])
    assert got["asked"] == "low" and got["course_declares_quality_tier"] is False, got
    assert got["stored_episode_tier"] == "low" and got["unstored_episode_tier"] is None, got
    assert got["episode_visuals"] == [None, None], got
    assert verification_job.course_episode_tiers("low") == ("low", verification_job.COURSE_TIER_WHEN_UNSTORED)


#: A synthetic still quote: two image rows, one regen per beat, one relimage base, two plates.
_IMAGES = verification_job.ImageQuote(rows=(("img-cheap", 0.039, True), ("img-dear", 0.134, True)), relimage_usd=0.04,
                                      relimage_cap=lambda n, paid: 1 if paid and n else 0, plate_budget=2, regens=1)


@pytest.mark.parametrize("tier", ["low", "medium"])
def test_a_course_is_priced_at_the_costlier_of_the_tiers_its_episodes_can_run_at(tier):
    course = {**json.loads(EXPECTED_COURSE_BODY), "quality_tier": tier}
    tiers = verification_job.course_episode_tiers(tier)
    each = [verification_job.estimate(verification_job.course_episode_body(course, t), images=_IMAGES) for t in tiers]
    est = verification_job.course_estimate(course, images=_IMAGES)
    lo, hi, _ = verification_job._SYLLABUS_BAND
    assert est.low == pytest.approx(lo + 2 * min(e.low for e in each))
    assert est.high == pytest.approx(hi + 2 * max(e.high for e in each))
    assert set(tiers) == {tier, "medium"}
    medium = verification_job.estimate(verification_job.course_episode_body(course, "medium"), images=_IMAGES)
    assert est.high >= hi + 2 * medium.high - 1e-9, "a course asked below medium is not bounded by medium"


def test_the_costlier_tier_sets_the_ceiling():
    """At 1 min a medium episode's band is dearer than a low one's, so a low course's ceiling is medium's: a course
    priced from the asked tier alone would print less than a medium episode can cost."""
    course = {**json.loads(EXPECTED_COURSE_BODY), "episode_duration_min": 1.0}
    low = verification_job.estimate(verification_job.course_episode_body(course, "low"), images=_IMAGES)
    medium = verification_job.estimate(verification_job.course_episode_body(course, "medium"), images=_IMAGES)
    assert medium.high > low.high, "precondition: at 1 min medium is the dearer episode"
    est = verification_job.course_estimate(course, images=_IMAGES)
    _, hi, _ = verification_job._SYLLABUS_BAND
    assert est.high == pytest.approx(hi + 2 * medium.high)


@pytest.mark.parametrize("tier", ["rich", "high", "cinematic", "ultra"])
def test_a_premium_course_tier_is_refused_before_anything_is_sent(harness, workers_src, tier):
    """POST /v1/courses runs no episode above medium (api #911; before it, every episode ran at medium), so a premium
    ask is refused rather than priced as something it cannot buy."""
    r = harness.run("--course", *OWNER, "--tier", tier, env={"STUB_POST_RESPONSE": COURSE_REPLY,
                                                             "WORKERS_SRC": workers_src})
    assert r.returncode == 1 and "--course takes --tier low or medium" in r.stderr, (r.returncode, r.stderr)
    assert harness.calls() == [] and r.stdout == ""
    with pytest.raises(ValueError):
        verification_job.course_episode_tiers(tier)


def test_a_course_plan_that_cannot_be_priced_says_so_in_one_line(capsys):
    rc = verification_job.main(["course-plan", "--topic", "t", "--duration", "0.167", "--tier", "low",
                                "--style", "Explainer", "--language", "en-US"])
    err = capsys.readouterr().err
    assert rc == 1 and err.startswith("cannot plan this course:") and len(err.strip().splitlines()) == 1, err


#: Run under the workers interpreter: the producer's own grant for a never-asked course episode.
_STILLS_GRANT_PROBE = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from workers.stages.visuals.policy import policy_for_job, scene_budget_for
grants = {}
for sub in ("trial", "free", "enthu", "pro", "payg", "pro_plus", "ultimate", None):
    for q in json.loads(sys.argv[2]):
        doc = {"user_id": "user_synthetic_owner", "quality_tier": q, "allow_premium": False}
        if sub:
            doc["subscription_tier"] = sub
        grants[f"{sub}:{q}"] = scene_budget_for(doc, policy_for_job(doc), opted_in=False, born_short=False).granted
qa = {"user_id": "test_user_e2e", "subscription_tier": "ultimate", "quality_tier": "medium", "allow_premium": False}
print(json.dumps({"grants": grants,
                  "qa_control": scene_budget_for(qa, policy_for_job(qa), opted_in=False, born_short=False).granted}))
'''


def test_the_implied_stills_bound_the_producers_grant(workers_src):
    """COURSE_EPISODE_IMPLIED_STILLS is not a restated number: the producer's own policy grants a never-asked course
    episode at most that many paid stills at every tier in COURSE_TIERS and every subscription, and reaches it. The
    tiers come from COURSE_TIERS itself, so widening it to a premium tier turns this pin red."""
    py = _workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv (set KFU_WORKERS_PYTHON): SKIPPED, not passed")
    probe = subprocess.run([py, "-I", "-c", _STILLS_GRANT_PROBE, workers_src,
                            json.dumps(verification_job.COURSE_TIERS)], capture_output=True, text=True, timeout=180)
    assert probe.returncode == 0, probe.stderr[-2000:]
    got = json.loads(probe.stdout.strip().splitlines()[-1])
    assert got["qa_control"] == 0, "positive control: a QA identity is granted no paid still"
    assert max(got["grants"].values()) == verification_job.COURSE_EPISODE_IMPLIED_STILLS, got["grants"]


def test_each_episode_is_priced_with_the_paid_stills_a_real_owners_episode_may_buy():
    course = json.loads(EXPECTED_COURSE_BODY)
    episode = verification_job.course_episode_body(course, "medium")
    assert verification_job.ordered_stills(episode) == verification_job.COURSE_EPISODE_IMPLIED_STILLS == 4
    assert verification_job.ordered_clips(episode) == 0
    with pytest.raises(verification_job.PricingUnavailable):
        verification_job.course_estimate(course)   # a still it cannot price is a refusal, never a guess
    without = verification_job.estimate({"quality_tier": "medium", "duration_min": 0.167})
    priced = verification_job.estimate(episode, images=_IMAGES)
    assert priced.high > without.high, "the implied stills are not in the episode's band"


def test_a_course_needs_the_ack_at_every_tier_its_episodes_can_run_at(harness, workers_src):
    r = harness.run("--course", *OWNER, env={"STUB_POST_RESPONSE": COURSE_REPLY, "WORKERS_SRC": workers_src})
    assert r.returncode == 3, (r.returncode, r.stderr)
    assert "T4 ESCALATION BLOCKED (tier=medium paid_stills=4 )" in r.stderr, r.stderr
    assert "priced and gated at low and medium" in r.stderr
    assert harness.calls("curl") == [], "a course that needs the ACK reached curl"


def test_the_course_gate_keys_on_the_episodes_it_orders(harness, workers_src):
    r = harness.run("--course", "--dry-run", *OWNER, "--duration", "1.0", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    assert "a real run would need the ACK (tier=medium duration=1.0min paid_stills=4 )" in r.stderr


@pytest.mark.parametrize("owner", [(), ("--on-behalf-of", "test_synthetic")])
def test_a_course_without_a_real_owner_is_refused_before_the_ack_and_sends_nothing(harness, workers_src, owner):
    """The orchestrator creates each episode on the owner's behalf, and the creation gate refuses an owner with no
    Clerk email: the key's own identity and every test_* id. So the course is refused before it is priced, gated or
    sent, dry run included."""
    for extra in ((), ("--dry-run",)):
        r = harness.run("--course", *extra, *owner, env={"STUB_POST_RESPONSE": COURSE_REPLY,
                                                         "WORKERS_SRC": workers_src})
        assert r.returncode == 1 and "--course needs --on-behalf-of <user_" in r.stderr, (r.returncode, r.stderr)
        assert "T4 ESCALATION" not in r.stderr and "would need the ACK" not in r.stderr
        assert harness.calls() == [] and r.stdout == ""


def test_a_course_whose_curriculum_generation_did_not_start_is_exit_5(harness, workers_src):
    harness.fresh_ack()
    r = harness.run("--course", *OWNER, env={"STUB_POST_RESPONSE": COURSE_REPLY_NOT_STARTED,
                                             "WORKERS_SRC": workers_src})
    assert r.returncode == 5, (r.returncode, r.stderr)
    assert "course_id=course_test_1" in r.stdout, "the course WAS created, so its id is printed"
    assert "did not start" in r.stderr and "Generate curriculum to proceed" in r.stderr


def test_a_course_is_posted_to_the_course_door_with_the_podcasts_headers(harness, workers_src):
    harness.fresh_ack()
    obo = ("--on-behalf-of", "user_abc123", "--on-behalf-of-email", "ops team@example.com")
    assert harness.run(*obo).returncode == 0                    # the podcast POST: the headers to match
    course = harness.run("--course", *obo, env={"STUB_POST_RESPONSE": COURSE_REPLY, "WORKERS_SRC": workers_src})
    assert course.returncode == 0, course.stderr
    podcast_post, course_post = [c for c in harness.calls("curl") if "POST" in c]
    headers = lambda call: [call[i + 1] for i, a in enumerate(call) if a == "-H"]
    assert headers(course_post) == headers(podcast_post), "the course POST does not carry the podcast's headers"
    assert course_post[course_post.index("POST") + 1] == "http://127.0.0.1:9/v1/courses"
    assert json.loads(course_post[course_post.index("-d") + 1]) == json.loads(EXPECTED_COURSE_BODY)
    assert "course_id=course_test_1" in course.stdout
    assert "status: http://127.0.0.1:9/v1/courses/course_test_1/status" in course.stdout
    assert harness.gets() == 0, "a course read a podcast's /status"


@pytest.mark.parametrize("flag", [("--wait",), ("--visuals",), ("--visuals-auto",), ("--motion-clips", "1"),
                                  ("--paid-stills", "off"), ("--short",), ("--format", "drama"),
                                  ("--content-rating", "pg"), ("--source-writeup", "wrt_synthetic")])
def test_a_flag_a_course_request_cannot_carry_is_refused_before_anything_is_sent(harness, flag):
    harness.fresh_ack()
    r = harness.run("--course", *flag, env={"STUB_POST_RESPONSE": COURSE_REPLY})
    assert r.returncode == 1 and f"--course does not take {flag[0]}" in r.stderr, (r.returncode, r.stderr)
    assert harness.calls() == [] and r.stdout == ""


@pytest.mark.parametrize("http,body,rc,needle", [
    ("422", '{"detail": "validation"}', 1, "REJECTED the request (HTTP 422) before creating a course"),
    ("403", '{"detail": "Content creation is temporarily limited to approved accounts."}', 1, "nothing was charged"),
    ("500", '{"detail": "boom"}', 8, "The course MAY have been created"),
    # A podcast's id key is not a course's: a reply naming no course_id says a course MAY exist.
    ("200", '{"job_id": "not_a_course"}', 8, "No course id in the api's reply (HTTP 200)"),
])
def test_a_course_post_is_classified_by_what_it_says_about_the_course(harness, workers_src, http, body, rc, needle):
    harness.fresh_ack()
    r = harness.run("--course", *OWNER, env={"STUB_POST_HTTP": http, "STUB_POST_RESPONSE": body,
                                             "WORKERS_SRC": workers_src})
    assert r.returncode == rc and needle in r.stderr, (r.returncode, r.stderr)


def test_a_course_post_transport_failure_says_the_course_may_exist(harness, workers_src):
    harness.fresh_ack()
    r = harness.run("--course", *OWNER, env={"STUB_POST_RESPONSE": COURSE_REPLY, "STUB_POST_EXIT": "28",
                                             "WORKERS_SRC": workers_src})
    assert r.returncode == 8 and "The course MAY have been created" in r.stderr and "timed out" in r.stderr


def test_a_signal_while_the_course_post_is_out_is_exit_8(harness, workers_src):
    """POST_STATE is `sent` before the course's curl, as before the podcast's: a stop with the POST in flight says a
    course MAY exist and exits 8, never 128+N, which says nothing was sent."""
    harness.fresh_ack()
    proc = subprocess.Popen(["/bin/bash", str(harness.script), "--course", *OWNER],
                            env=harness.env({"STUB_POST_RESPONSE": COURSE_REPLY, "STUB_POST_DELAY": "2",
                                             "WORKERS_SRC": workers_src}),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.time() + 30
        while not any("POST" in c for c in harness.calls("curl")) and time.time() < deadline:
            time.sleep(0.05)
        assert any("POST" in c for c in harness.calls("curl")), "the course POST never went out"
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 8, (proc.returncode, err)
    assert "Stopped (SIGTERM) after the POST went out: a course MAY exist" in err


def test_help_documents_the_course_mode(harness):
    r = harness.run("--help")
    assert r.returncode == 0
    for needle in ("--course", "POST", "/v1/courses", "GET /v1/courses/<id>/status", "AND at medium", "the ACK",
                   "paid stills", "user_…"):
        assert needle in r.stdout, needle


# ---------------------------------------------------------------------------------------------
# --end-cta: the opt-in video ending, sent as body.end_cta (schemas 2.90.0, api #956)
# ---------------------------------------------------------------------------------------------

def test_the_ending_is_asked_for_by_its_parts_in_their_order(harness):
    env = {"KFU_WORKERS_REPO": "/nonexistent"}
    r = harness.run("--dry-run", "--visuals", "--end-cta", "share, LIKE", env=env)
    assert r.returncode == 0, r.stderr
    body = json.loads(r.stdout)
    assert body["end_cta"] == ["like", "share"]
    del body["end_cta"]
    plain = harness.run("--dry-run", "--visuals", env=env)
    assert plain.returncode == 0, plain.stderr
    assert body == json.loads(plain.stdout)  # nothing else in the request moves
    assert harness.calls() == []


def test_all_asks_for_every_part_of_the_ending(harness):
    r = harness.run("--dry-run", "--short", "--end-cta", "all", env={"KFU_WORKERS_REPO": "/nonexistent"})
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["end_cta"] == ["like", "subscribe", "share", "comment"]


def test_a_part_the_api_does_not_accept_is_refused_before_anything_is_sent(harness):
    r = harness.run("--dry-run", "--visuals", "--end-cta", "like,follow", env={"KFU_WORKERS_REPO": "/nonexistent"})
    assert r.returncode != 0
    assert "not follow" in r.stderr, r.stderr
    assert harness.calls() == []


def test_a_run_that_makes_no_video_does_not_take_the_ending(harness):
    """The default opts out of visuals, so the visuals worker never closes a video on the ending: refused, not paid."""
    r = harness.run("--dry-run", "--end-cta", "all", env={"KFU_WORKERS_REPO": "/nonexistent"})
    assert r.returncode == 1, (r.returncode, r.stderr)
    assert "--end-cta needs a run that makes a video" in r.stderr, r.stderr
    assert harness.calls() == []


@pytest.mark.parametrize("makes_a_video", [
    ("--short",),
    ("--visuals",),
    ("--visuals-auto",),
    ("--visuals-auto", "--duration", "0.167"),
    ("--visuals-auto", "--duration", "0.5"),
    ("--motion-clips", "1"),
], ids=["short", "visuals", "visuals-auto-default", "visuals-auto-explicit-default", "visuals-auto-0.5",
        "motion-clips"])
def test_every_run_that_can_make_a_video_takes_the_ending(harness, request, makes_a_video):
    """The refusal above covers only the certain opt-out: each flag that can make a video keeps the ending, and its
    body carries it, so a guard tightened past the opt-out goes red here instead of refusing a paid run. A 10 s
    --visuals-auto run is among them: it makes a video whenever its non-fiction blueprint completes (the note at
    --visuals-auto). Only the clip purchase is priced, so only it needs a workers tree."""
    if makes_a_video[0] == "--motion-clips":
        env = {"WORKERS_SRC": request.getfixturevalue("workers_src")}
    else:
        env = {"KFU_WORKERS_REPO": "/nonexistent"}
    r = harness.run("--dry-run", *makes_a_video, "--end-cta", "like", env=env)
    assert r.returncode == 0, (r.returncode, r.stderr)
    assert json.loads(r.stdout)["end_cta"] == ["like"]
    assert harness.calls() == []


@pytest.mark.parametrize("mixed", ["all,comment", "all,all"])
def test_all_stands_alone(harness, mixed):
    r = harness.run("--dry-run", "--visuals", "--end-cta", mixed, env={"KFU_WORKERS_REPO": "/nonexistent"})
    assert r.returncode != 0
    assert "all stands alone" in r.stderr, r.stderr
    assert "not all" not in r.stderr, r.stderr


def test_a_course_does_not_take_the_ending(harness, workers_src):
    """The course door's own refusal, not the ending guard's: the guard refuses this run too."""
    r = harness.run("--course", "--dry-run", *OWNER, "--end-cta", "all", env={"WORKERS_SRC": workers_src})
    assert r.returncode != 0 and "--course does not take --end-cta" in r.stderr, (r.returncode, r.stderr)


# ---------------------------------------------------------------------------------------------
# --say: how names are said, sent as body.pronunciations
# ---------------------------------------------------------------------------------------------

def test_a_name_and_its_respelling_are_sent(harness):
    env = {"KFU_WORKERS_REPO": "/nonexistent"}
    r = harness.run("--dry-run", "--say", "Ngozi=nuh-GOH-zee; Siobhan = shiv-AWN", env=env)
    assert r.returncode == 0, r.stderr
    body = json.loads(r.stdout)
    assert body.pop("pronunciations") == [{"surface_form": "Ngozi", "alias": "nuh-GOH-zee"},
                                          {"surface_form": "Siobhan", "alias": "shiv-AWN"}]
    plain = harness.run("--dry-run", env=env)
    assert body == json.loads(plain.stdout)  # nothing else in the request moves


@pytest.mark.parametrize("half", ["Ngozi", "Ngozi=", "=nuh-GOH-zee"])
def test_half_a_pronunciation_is_refused_before_anything_is_sent(harness, half):
    r = harness.run("--dry-run", "--say", half, env={"KFU_WORKERS_REPO": "/nonexistent"})
    assert r.returncode != 0 and "--say takes name=respelling" in r.stderr, r.stderr
    assert harness.calls() == []


def test_a_course_does_not_take_a_pronunciation(harness, workers_src):
    r = harness.run("--course", "--dry-run", *OWNER, "--say", "Ngozi=nuh-GOH-zee", env={"WORKERS_SRC": workers_src})
    assert r.returncode != 0 and "--course does not take --say" in r.stderr, (r.returncode, r.stderr)
