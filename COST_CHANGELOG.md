# kitesforu-qa Cost Changelog

Per Tenet 7 (cost transparency): every change affecting per-unit cost is documented here.

## 2026-12-28 — a social short can be judged by up to seven personas, from up to five (more reviewer tokens, not measured; no product call)

**Files:** `hero_users/personas/tess-feed-scroller.yaml`, `hero_users/personas/ines-video-maker.yaml` (both added in #242),
`hero_users/README.md`, this entry.
A review costs more: one more review agent (Ines) watches every short, and a second (Tess) when the typical users are
asked for too. Each is one Claude agent that reads the brief and the frames; its tokens were not measured, so no dollar
figure is given. `story_judge.py --persona ines-video-maker`, run only when asked, sends about 450 more prompt tokens
than the default, about $0.0001 to $0.0003 a job. No product job calls a persona, so what a user's job costs does not
change. Pricing-page implication: none.

## 2026-12-26 — the verification job can make a piece through the Canvas intake (`--through-intake`: ~$0.18-5.10 a run at the default 30 s and medium, an estimate; ACK-gated; $0 change on every other run)

**Files:** `scripts/create_verification_job.sh`, `scripts/verification_intake.py` (new), `src/kitesforu_qa/event_stream.py`
(new), `src/kitesforu_qa/execute_reply.py` (new), `scripts/{canary_loop,verification_flows}.py`, `tests/test_verification_intake.py` (new),
`tests/test_create_verification_job.py`, this entry.

**What a run buys.** The intake's model calls (`POST /v1/create/understand`: eight discovery passes, the brief, the
material), priced at ~$0.034-0.059: the mean and the most of 86 intakes over the 30 days to 2026-12-26, from the api's
per-attempt logs. Pasted notes add ~$0.0016 per 1,000 characters (an estimate: ten calls read them whole). Then one
piece made from the brief at the quality the person picks, untouched = medium, priced at `--duration` (default 0.5 min)
as the costlier of an episode and a short, each with the paid stills, relimage bases, plates and clip the producer may
grant it (`verification_job.producer_grant`, the largest over every subscription): ~$0.15-2.54 as an episode,
~$0.15-2.42 as a short plus the born-short stills it does not bound, and up to ~$5.04 when the brief is an invented
story on a paid account, whose pictures the api turns on. A run that needs no ACK (`--tier low`) leaves those pictures
out of its price and stops before Create on such a brief. The high end is an estimate of the most a run costs, not a bound; a free owner's
grant is smaller. The run refuses Create on a brief longer than the length priced. Untouched, it runs at medium, so every default
run needs the founder ACK, as a plain `--tier medium` run does. The same change prices a class's outline call at the
12,000 answer tokens it asks for, not 4,000: the `--class` high end rises by ~$0.058.
**Pricing-page implication:** none: it is a test path; the price a user sees is not changed.

## 2026-12-16 — story_judge judges a script a Google model wrote with gpt-5.4-mini rather than refusing it (at most ~$0.0759 a judged Google-written job, against $0 refused on this stack and at most ~$0.0416 on Gemini Flash before it; every other job unchanged)

**Files:** `scripts/story_judge.py`, `tests/test_a_judge_never_grades_its_own_familys_writing.py`,
`tests/test_a_dry_run_renders_the_brief_and_calls_no_model.py`, `tests/test_each_judge_packet_is_answered_by_its_family.py`,
this entry.

**What a run buys.** Without `--model`, a job is judged by the first of gemini-2.5-flash and gpt-5.4-mini whose family
wrote none of its script, so a Google-written script makes story_judge's two calls (`classify()`, then the judge) on
gpt-5.4-mini at $0.75/$4.50 per 1M tokens, with the same 8,000-token output cap as the Gemini path. On a synthetic
8,000-character transcript (characters / 4: the classify prompt 7,038 characters, the largest rubric's judge prompt
13,710) the two calls cost at most ~$0.0759 (input ~$0.0039, both outputs at the cap ~$0.0720), against ~$0.0416 on
gemini-2.5-flash ($0.30/$2.50). The stack's same-family rule refused these jobs at $0; before it, Gemini judged them
for its own family. Every other job is still judged by gemini-2.5-flash, and `--model` is never swapped.
**Pricing-page implication:** none. No product's per-unit cost moves; this records what the QA judge buys.

## 2026-12-16 — the prompt eval's google judge defaults to a model the workers price, and its ceiling and spend line count a retry's resent reply and a billed reply with no text (COST-NEUTRAL per call; the printed refused-reply ceiling rises ~$0.012 a packet on gpt-5.4-mini, ~$0.005 on gemini-3.5-flash-lite)

**Files:** `src/kitesforu_qa/prompt_eval/judging.py`, `src/kitesforu_qa/model_replies.py`, `eval_set/README.md`,
`tests/test_each_judge_packet_is_answered_by_its_family.py`, this entry.
COST-NEUTRAL because no call is added and none grows. The google default moves from gemini-2.5-flash, which the
workers' catalog retired on 2026-12-01 ("Google answers its calls with gemini-3.5-flash-lite at the same $0.30/$2.50")
and no longer prices, to gemini-3.5-flash-lite at the same $0.30/$2.50 per 1M tokens. A retry's correction quotes at
most 800 characters of why the reply was refused. The rest is what is printed: the "if every reply is refused" ceiling
now adds what each retry resends, the refused reply (at most the 16,000-token cap) and the correction, 16,251 input
tokens a packet; and a call the provider billed with no text, which the spend line counted at $0, is counted, while a
call that got no usage back (a timeout) is named as tokens unknown. Pricing-page implication: none.

## 2026-12-14 — the writeup estimate's high end prices the output caps the request seam sends (`--writeup` ~$0.001-0.017 → ~$0.001-0.072)

**Files:** `scripts/verification_flows.py`, `tests/test_verification_flows.py`, this entry.
COST-NEUTRAL because only the printed estimate changes; no request a run sends changes. **Pricing-page implication:** none.

## 2026-12-14 — the verification estimate's clip high end stops at the producer's per-job clip ceiling (`--tier high --motion-clips 1`, 5 min: ~$1.37-8.23 → ~$1.37-6.96)

**Files:** `scripts/verification_job.py`, `tests/test_create_verification_job.py`, this entry.
COST-NEUTRAL because only the printed estimate changes: no provider call, no job, and the body sent is unchanged.
**Pricing-page implication:** none.

## 2026-12-13 — the class and writeup estimates price gpt-5.6-luna, the model course-workers now sends (`--class` ~$0.55-6.42 → ~$0.49-6.34, `--writeup` ~$0.008-0.14 → ~$0.001-0.017; what a run buys is unchanged)

**Files:** `scripts/verification_flows.py`, `tests/test_verification_flows.py`, this entry.
COST-NEUTRAL because it changes only the printed estimate: no request a run sends changes. kitesforu-course-workers main moved the class syllabus, quiz,
writeup research and writeup generate defaults from gpt-4o to gpt-5.6-luna; no class or writeup service sets
`LLM_MODEL`, and luna leads each call's failover chain. Priced at gpt-4o, the class estimate OVERSTATED what that code
bills: the syllabus and 4 quiz calls go from ~$0.060-0.22 to ~$0.005-0.15 (low: the backup's gpt-4o medians at the
least their tokens cost on luna, 0.08x; high: each call's two requests at the 8,000 and 16,000 output caps the request
seam sends luna, the retry after an empty answer included). A writeup goes from ~$0.008-0.14 to ~$0.001-0.017 (the
booked gpt-4o writeups at luna's $0.20 input and $1.20 output rates; the median is 3,344 tokens only if it was booked at
gpt-4o's $2.50/M, 33,440 at the $0.25/M default before course-workers #105, which the 2026-12-14 entry covers), which leaves luna's
reasoning tokens out and says so, so whether the old writeup figure overstated is not shown. Both arms are `plan` from
qa 92b44db and from this change on one kitesforu-workers b12714c5f tree. It prices course-workers main, not an older
image a service may still serve.
**Pricing-page implication:** none.

## 2026-12-13 — the verification estimate prices what the producer grants for a purchase, not only what it orders ($0)

**Files:** `scripts/verification_job.py`, `tests/test_create_verification_job.py`, this entry.
COST-NEUTRAL because only the printed estimate changes: no provider call, no job, and the body sent is byte-identical.
Its high end now prices the producer's own grant (`policy_for_job` + `scene_budget_for`, the largest over every owner),
which from kitesforu-workers #3731 can exceed the order. At 1 min, `--tier medium --motion-clips 1` goes from ~$3.06 to
~$5.21 with stills and from ~$1.02 to ~$5.21 without. On workers origin/main (before #3731) the estimate line is
byte-identical in the 12 bodies measured (medium/high/ultra x 1-2 clips x stills on/off, 1 min).
Pricing-page implication: none.

## 2026-12-13 — story_judge refuses a judge of the writer's own family, and gains --dry-run ($0 or less)

**Files:** `scripts/story_judge.py`, `src/kitesforu_qa/script_writer.py` (new), `scripts/acceptance_gate.py`,
`scripts/full_artifact_checker.sh`, the persona YAMLs, four test files, this entry.
COST-NEUTRAL OR LOWER because nothing adds a call: a judged job still makes story_judge's two Gemini Flash calls, a job
the model-family rule refuses and every `--dry-run` stop before the first (Firestore reads only), and the checker's edge
arm runs the gate's local numpy probe on one more local ffmpeg extraction. Pricing-page implication: none.

## 2026-12-08 — a restatement run sends each output, and the two synthetic controls, to one labeller per family (a ceiling of ~$0.073-0.075 a packet on gpt-5.4-mini, ~$0.041 on gemini-2.5-flash; $0 on every other path)

**Files:** `src/kitesforu_qa/prompt_eval/restatement.py`, `restatement_controls.py`, `restatement_report.py`,
`label_agreement.py`, `hand_labels.py` (new), `packets.py`, `judging.py`, `unblind.py`, `cli.py`, `fixtures.py`,
`eval_set/README.md`, two test files, this entry.

**What a run buys.** `packets --role restatement` adds one packet per output per family, plus the two controls'
packets per family; `judge` prices and sends them as it does every packet (one call, a second only on a refused reply
or a failed call). The packets built on 2026-12-08 for the witness's draft and shipped script, the reference and the
two controls hold ~1,580-3,990 input tokens each (characters / 4), so at the workers' `origin/main` 0a373d0c2a53
prices and the 16,000-token output cap a packet costs at most ~$0.073-0.075 on gpt-5.4-mini and ~$0.041 on
gemini-2.5-flash: that run's 5 packets a family are at most ~$0.37 and ~$0.20, twice that plus the resent replies
(16,251 input tokens a packet, 2026-12-16 entry) if every reply is refused. The default roles are unchanged (verdict and defects), so a run that does not ask for restatement sends
nothing new.

**Pricing-page implication:** none. No product's per-unit cost moves; this records what the eval's labellers buy.

## 2026-12-08 — the prompt eval's openai and google judges can be called: one call per unanswered packet (a ceiling of ~$0.074 a packet on gpt-5.4-mini, ~$0.041 on gemini-2.5-flash; $0 on every other path)

**Files:** `src/kitesforu_qa/model_replies.py` (new), `src/kitesforu_qa/prompt_eval/judging.py` (new),
`src/kitesforu_qa/prompt_eval/judge_prices.py` (new), `src/kitesforu_qa/prompt_eval/cli.py`, `unblind.py`,
`__init__.py`, `__main__.py`, `scripts/story_judge.py`, `src/kitesforu_qa/scorecard/vlm.py`, `pyproject.toml`,
`eval_set/README.md`, `tests/test_each_judge_packet_is_answered_by_its_family.py`, this entry.

**What a run buys.** `prompt_eval judge --family openai|google` sends each unanswered packet of that family to one
model, and once more only when the reply is refused or the call fails. A packet's ceiling is its input (characters /
4) at the input rate plus the 16,000-token output cap at the output rate. At the defaults and the workers'
`origin/main` 0a373d0c2a53 prices (gpt-5.4-mini $0.75/$4.50, gemini-2.5-flash $0.30/$2.50 per 1M tokens; input from
`config/model_catalog.csv`, output from `common/pricing.py`), the two judging runs built on 2026-12-08 (~2,350 and
~3,950 input tokens a packet) cost at most ~$0.074-0.075 a packet on gpt-5.4-mini and ~$0.041 on gemini-2.5-flash,
twice that plus the resent replies (16,251 input tokens a packet, 2026-12-16 entry) if every reply is refused.
`--dry-run` prints that ceiling and sends nothing; the anthropic family
writes briefs and calls nothing. A real run prints the provider-reported tokens and their $.

**Moved, not added.** story_judge's Vertex call and vlm's OpenAI leg now go through `model_replies`: story_judge sends
the same body. vlm's OpenAI leg sends `max_completion_tokens: 200` where it sent `max_tokens: 200` (the same cap) and
no longer needs the openai SDK, so a `--vlm` run with `OPENAI_API_KEY` set and no SDK installed now calls gpt-4o-mini
(~$0.001 a beat) where it skipped that leg.

**Pricing-page implication:** none. No product's per-unit cost moves; this records what the eval's judges buy.

## 2026-11-22 — the acceptance gate holds a video to its ask and reads cut text, one-sided bands and faint end crops ($0)

**Files:** `scripts/acceptance_gate.py`, `src/kitesforu_qa/edge_band.py`, `src/kitesforu_qa/faint_edge_cut.py`,
`src/kitesforu_qa/truncated_text.py`, `src/kitesforu_qa/harness/checks/visual.py`, two test files, this entry.
COST-NEUTRAL because every new probe reads what the gate already fetched (the master's ffprobe duration, the job doc's
`inputs.duration_min`, the extracted frames) with local CPU only: numpy and the tesseract binary the harness already
runs. No provider call and no job. Pricing-page implication: none.

## 2026-11-07 — the verification job can create the smallest class, writeup, course video export and SCORM export (`--class`: ~$0.55-6.42 a run at medium; `--writeup`: ~$0.008-0.14; each plus its cover's unpriced calls; `--course-video-export` and `--scorm-export`: unpriced; every run ACK-gated; $0 change on every other run)

**Files:** `scripts/create_verification_job.sh`, `scripts/verification_flows.py` (new), `scripts/verification_job.py`,
`tests/test_verification_flows.py` (new), `tests/test_create_verification_job.py`, this entry.

**What each run buys.** A `--class` run is `POST /v1/classes` (a K-12 class at Grade 5: 3 lessons x `--duration`, 3
questions each, autopilot) and its one trigger, `POST /v1/classes/<id>/curriculum/generate`: one syllabus LLM call,
then 3 lesson podcast jobs and 4 quiz LLM calls. The class door stores no tier, so each lesson runs at medium; a lesson
sends no visuals key and its owner is a real account, so it is priced as a course episode is, with up to 4 paid stills
through the producer's own still quote: ~$0.16-2.07 a lesson at the 10 s default, ~$0.49-6.20 for the three (workers
origin/main `db8ff789`). The five LLM calls are gpt-4o, ~$0.060-0.22: the low end is their medians in the private
backup of the classes deleted on 2026-11-08 (14 syllabus and 131 quiz calls record their tokens), the high end every
output at the code's 4000-token cap. That is ~$0.55-6.42 a run.
A `--writeup` run is `POST /v1/writeups` (one format, `linkedin_post`) and `POST /v1/writeups/<id>/generate`: one
research call and the format's generate passes, at medium, ~$0.008-0.14. The low end is the median booked cost of the
47 writeups in the same backup that record one. The high end is the one measured planner-v2 writeup ($0.036 booked,
kitesforu-course-workers COST_CHANGELOG 2026-07-27) with every token at gpt-4o's output rate, because course-workers
books every writeup token at the input rate. Neither prices the cover (covercore: 1 concept call and up to 4 vision
checks, gpt-4.1-mini), which is not priced because the code caps no candidate image's size. A
`--course-video-export <course_id>` run is one `POST /v1/courses/<id>/continuous-video`: compute only, zero credits
and no provider, not priced because this script carries no Cloud Run rate. A `--scorm-export <class_id>` run is one
`POST /v1/classes/<id>/export/scorm` for a finished class: compute only and no provider, charged to the owner as a
flat credit fee, not priced for the same reason. Each estimate says what it leaves out, and every run of the four
needs the ACK. The other modes send the bytes they sent before, except that a value flag given a flag or nothing
now refuses and sends nothing.

**Pricing-page implication:** none. No product's per-unit cost moves; this records what the verification tool buys.

## 2026-11-03 — the acceptance gate grades a job that asked for no visuals as its audio (cost-NEUTRAL per unit)

**Files:** `scripts/acceptance_gate.py`, `scripts/verification_job.py` (the producer's reasons and its one workers
checkout), `src/kitesforu_qa/harness/` (`artifact.py`, `checks/audio.py`), `src/kitesforu_qa/utils/audio.py`,
`src/kitesforu_qa/visual_readiness.py` (comment), `hero_users/RUBRIC.md`, `tests/producer_tree.py`,
`tests/test_one_visual_readiness_rule.py`, `tests/test_the_acceptance_gate_grades_an_audio_only_job_as_audio.py`, this
entry.

COST-NEUTRAL per unit because no provider, model, job or Firestore write is added. Grading a job that asked for no
visuals adds one public-bucket read of its audio master (1.6 MB on the witness; about $0.0002 of egress at list price,
an estimate), as the video path reads its mp4, plus ffprobe/ffmpeg and one file by a local `git archive`.
**Pricing-page implication:** none.

## 2026-10-28 — the verification job can create the smallest course (`--course`: ~$0.08-4.20 a run at `--tier low`, every run ACK-gated; $0 change on every other run)

**Files:** `scripts/create_verification_job.sh`, `scripts/verification_job.py`, `tests/test_create_verification_job.py`,
this entry.

**What a `--course` run buys.** One `POST /v1/courses` with 2 episodes x `--duration` (10 s by default): one curriculum
call (gpt-4o, a median of ~$0.007 and at most $0.035 over the 130 courses that record their tokens, read 2026-10-28),
then 2 podcast jobs the course orchestrator creates through the api. Each episode runs at the course's stored
`quality_tier`, or at `medium` when the doc stores none: the course door stores none before kitesforu-api #911 and the
asked tier from it on. This script cannot see which api revision serves, so it prices and gates each episode at both:
the printed range runs from the cheaper tier's low end to the costlier tier's high end. `--course` takes `--tier low`
or `medium` only, because the course door runs no episode above medium. An episode sends neither visuals key, and its
owner is a real account (`--course` refuses any other), so the producer's implied share lets it buy up to 4 paid
stills; a test runs the producer's own `policy_for_job` and `scene_budget_for` to hold that bound. Those stills, their
relimage bases and character plates are priced through the producer's own still quote, as a dollar ceiling. The
audio, visuals-authors and curriculum terms are measured maxima, not bounds. The estimate at `--tier low` is
~$0.08-4.20, and at `--tier medium` ~$0.33-4.17. A `medium` episode needs the ACK, so every course run does. The other
modes send the bytes they sent before.

**Pricing-page implication:** none. No product's per-unit cost moves; this records what the verification tool buys.

## 2026-10-10 — the verification job buys paid clips and stills on a QA identity, and its estimate is computed from the body it sends and priced by the code that buys it (opt-in `--motion-clips` only: ~$0.75-3.05 per `--tier low --motion-clips 2` run at 10 s, ~$0.75-3.19 at 1 min; $0 change on every run without a purchase)

**Files:** `scripts/create_verification_job.sh`, `scripts/verification_job.py` (new),
`src/kitesforu_qa/visual_readiness.py` (new), `src/kitesforu_qa/job_status.py` (new),
`src/kitesforu_qa/settled_clips.py`, `src/kitesforu_qa/harness/artifact.py`, `scripts/canary_loop.py`,
`scripts/narration_sync_audit.py`, `scripts/capture_starved_measurements.py`,
`src/kitesforu_qa/integrations/kitesforu_api.py`, `src/kitesforu_qa/cli.py`, `scripts/acceptance_gate.py`,
`scripts/post_deploy_fiction_census.py`, `scripts/verification_job_census.py` (new, read-only), the tests, this
entry. PR #175, all six rounds. The status and readiness files change WHEN a poller stops, never what a job buys.

**This is the record #175 owed since round 2.** Round 1 added `--motion-clips N`
(`visual_options.motion_clips`). Round 2 (`212ee49`) also began sending `real_images: true,
max_images: 6` with every such run, which bought up to 6 paid stills, and wrote no entry here (round-2
cost D1, claims D3). Round 3 (`9d334fc`) cut that to 3 at `--tier low` and 4 at any other tier: workers
`scene_budget.resolve_ceiling` renders at most 3 at `low` for every subscription, so the round-2/3 triage's
"the estimate must include up to 12 paid stills" is RETRACTED; 12 is the ultimate tier's entitlement cap
(`tier_cap`), not what this body can render (round-5 claims D7). Round 4 priced both purchases from the
producer. Round 5 prices them through the producer's own selection and pricing functions (kitesforu-workers
PR "a purchased hero clip is quoted by the code that selects it"; #175 depends on it), and adds the paid
pictures and LLM spend round 4 left out.

**What a run buys, by flag.** The default T3 run, `--tier`, `--visuals`, `--visuals-auto`, `--short`,
`--format`, `--language`, `--content-rating` and `--source-writeup` send the same bytes as qa main
`c0a3fee`: six variants, `cmp` on the bodies (round-5 claims D4 re-derived it against main itself, with
main's script sending into a stubbed curl). Only `--motion-clips N` buys clips (N x 12 credits) and, unless
`--paid-stills off`, 3 or 4 stills (1 credit each, charged upfront; on a `completed` job the api refunds
stills it never rendered). The credit figures are api `option_pricing` via `compute_credit_breakdown`
(`podcast_services.create_job`).

**Per-run provider $: an ESTIMATE, not a measured job.** Command:
`create_verification_job.sh --tier low --style Explainer --motion-clips 2 --visuals-auto --dry-run`, priced
from kitesforu-workers at the seam PR's head (the same catalog as origin/main `66f5c4f1db79`, the image
`kitesforu-worker-visuals` serves). It prices ONE PLAN:

| term | range | how |
|---|---|---|
| audio | ~$0.025-0.17 at 10 s, ~$0.025-0.30 at 1 min | the T3 band, measured on a 10 s job, widened to the census tail in round 6 (claims 1). That job ran no blueprint `architect` stage and no `music` bed; some low jobs run both, so the high end is the larger of the scaled band and the costliest finished job's non-visual cost for that tier and duration: $0.165 over 194 low 10 s jobs, $0.298 over 31 low 1-min jobs (read-only census 2026-10-10, `scripts/verification_job_census.py --section audio`). An observed maximum, not a bound |
| visuals authors | $0-0.15 | the visuals pass's LLM stages (diagram/figure/geometry author, art director). MEASURED, not a bound: read-only census 2026-10-10, newest 600 `podcast_jobs` by `created_at`, the 471 with a visual compartment and an author stage: median $0.064, p95 $0.126, max $0.152. Also on `--visuals-auto` runs, which run these stages and used to print $0.025 |
| 2 purchased clips | $0.72-1.28 | `hero_clip_choice.quote_hero_clip`, which composes the row, route, price and gate functions `veo_hero` calls (workers #3280's fix round), on the budget AND the arm `policy_for_job` builds from this body. Six cells, three beat shapes x fal bound or not. **Serving (fal bound; `FAL_KEY` is set on the serving visuals worker):** $0.36 on all three, minimax/h3/image-to-video (plain), minimax/h3/reference-to-video (anchored, reference route) and the same row first-frame (the plain beat of an anchored pass). **Failover (no fal key):** veo-3.1-lite $0.18 (6 s, plain), veo-3.1-fast $0.64 (8 s reference, anchored), veo-3.1-fast $0.48 (6 s first-frame, the plain beat of an anchored pass; round 5 priced that beat at the plain pass's $0.18). Low end = serving, high end = the dearest reachable cell. With `--paid-stills off` the anchored-pass cells are unreachable (a plate needs paid generation). A cell the pass would refuse is $0 and names the gate; a selection that raised refuses to price |
| up to 3 paid stills | $0.009-0.80 | the enabled, unretired `per image` IMAGE rows: flux-schnell $0.003 x1 up to gemini-3-pro-image $0.134 x(1 + the producer's `SCENE_VERIFY_REGENS_PER_BEAT`, 1). A DOLLAR ceiling at the dearest row, not a render count: 072c32c4 booked 8 renders on a grant of 3, all at $0.039 (round-6 cost C2). A verify REJECT can add a render on another row; not bounded. The scene-verify vision judge (well under $0.01 per run, not booked under `costs.*`) is not added |
| up to 3 relimage bases | $0-0.12 | `scene_budget.relimage_cap(3, allow_paid)` at `image_cost_ledger.price_of(RELIMAGE)` ($0.039), what the ledger books them at |
| up to 4 character plates | $0-0.54 | `character_anchors.ANCHOR_PLATE_BUDGET` new plates per plan, each at most the dearest reference-capable row (gemini-3-pro-image $0.134). A fiction run is the likeliest to draw them; the term is priced for every purchase |
| **total** | **~$0.75-3.05 at 10 s; ~$0.75-3.19 at 1 min** | the sum, as the dry-run prints it (`... --motion-clips 2 --visuals-auto --dry-run`, with and without `--duration 1.0`). Round 5 printed ~$0.75-2.91 at 10 s: the +$0.14 is the audio tail. At 10 s the coverage warning fires; 1 min is the shape a paid T4 should use |

**What one plan does NOT bound, named on the printed line:** a re-planned pass (the mux's script-moved
refusal, `mux_gate.REPLAN_CAP` = 3) can buy stills, relimage bases and plates again; a character whose
description changed can be redrawn once; a born-short (`--short`) also reaches `short_photoreal` and
`concrete_referent_images`, which print as NOT BOUNDED.

**Both arms of the plates/relimage fix, on the purchased population.** Census 2026-10-10 (command:
`scripts/verification_job_census.py --section images`), the 22 purchased jobs that booked `costs.visuals_images` (all ultra,
`max_images` 6, `motion_clips` 3): the round-4 still-only bound (6 x $0.134 x 2 = $1.608) is exceeded by 2
(44eca8ae $1.742, cb90e9c5 $1.825); the round-5 one-plan bound ($1.608 + 4 x $0.039 + 4 x $0.134 = $2.30)
by 0. Those docs predate the 2026-10-01 ledger rework, so `scenes` may count showings, not renders.

A purchased clip lands on the PURCHASED arm only. `policy_for_job` sizes the entitlement allowance
($0.45/4 s: veo-3.1-lite $0.12 or minimax reference-to-video $0.30, the arm workers #3273 discusses)
only when `vo_motion == 0`. So a run that buys clips never also draws entitlement clips.

**Yes, a QA identity can now spend.** With `visual_options` present, workers
`scene_budget.resolve_scene_budget` returns at its passthrough (`scene_budget.py:363`), before the
QA-identity hard zero (`:377`). `policy_for_job` builds the purchased hero budget whenever
`vo_motion > 0`, whoever owns the job. Default runs send no `visual_options`, so the workers line
"`create_verification_job.sh` ... runs stay $0 forever" (workers COST_CHANGELOG.md:14465, written
about the born-short floor) still holds for every run without `--motion-clips`. `test_user_e2e`
holds `tier: ultimate` (`users/test_user_e2e`, read-only, 2026-10-08). The live api sets no
`TEST_USER_ID`; the control was that the same probe found `MODE` and `ALLOW_TEST_API_KEY`. So the
api's free-tier clamp does not reach the default identity. With `--on-behalf-of` a free user it
does, and the script exits 6 instead of reporting a purchase the api dropped.

**Operator-facing estimate print** (the spend ledger records it verbatim):
- Unchanged for every run without a purchase, except `--tier X --visuals` (it leads with a total:
  `~$LO-HI = audio <band> + visuals (~$0.10-0.50; ...)`) and `--visuals-auto` (it adds the authors band).
- With a purchase: `~$LO-HI = audio ... + visuals authors ... + N paid clip(s) $a-b + up to M paid
  still(s) $c-d + up to R relimage base(s) $0-e + up to 4 character plate(s) $0-f`, plus one line per
  priced row, cell and term, and the ONE PLAN line.

**Wait-loop cost.** `--wait` on a run that asked for a video waits for the video to be ready AND its clip
array to settle. Bounds are by wall clock and never start a poll that would end past them: audio-only
1800 s, a video 5400 s, purchased clips 10800 s. It polls every 15 s until the audio completes, then every
60 s. So a run whose audio never completes reads `/status` up to 360 times (5400 / 15) on a video wait and
up to 720 times (10800 / 15) on a purchase; a run whose audio completes reads ~90 or ~180 times after it.
Round 4 said "at most ~90 extra"; that covered only the post-audio phase (round-5 cost NIT-2). Each read
is a GET: api #867 moved the refund transaction off this poll. Census 2026-10-10: created -> video object,
18 of 443 non-purchased jobs after 5400 s, 3 of 21 purchased jobs after 10800 s; a paid `--wait` can still
run out while the job is healthy (exit 4). ROUND 6 WAITS LONGER IN ONE CASE, on purpose: a failure reason
beside a `rendering`/`assembling` ladder (a retry the producer's watchdog makes or owes) used to end the wait
after two reads with exit 5; it is now waited out to the producer's terminal stamp or the budget, up to ~180
more reads on a purchase. Only the producer's four by-design reasons, imported from workers
`video_skip_reasons`, still end it early.

**Pricing-page implication:** none. This is QA tooling, and user prices are unchanged.

## 2026-09-06 — the T4 estimate print learns the story-topic price; #173's owed record lands ($0 per-unit; operator-facing EST only)

**Files:** `scripts/create_verification_job.sh` (EST case arm + comments), `COST_CHANGELOG.md`
(this entry).

**$0 per-unit delta** — nothing here changes what a job costs; it changes what the OPERATOR is
told before spending, and the spend ledger consumes the printed string verbatim. Two things:

1. **#173's owed record.** The merged #173 is docs-only after its round: the payload is
   byte-identical (style stays contract-required; the omission draft 422'd and was reverted).
   The record at the site of the default: a manufactured `style=Explainer` voided a $1.56 T4
   (`e9466de1` bought a segment_plan of nothing); schemas 2.81.0's `UMBRELLA_ALIAS_KEYS` defuses
   the genre discard; pass `--style` matching the topic on routing T4s. This entry exists because
   the #173 cost lens found it missing — the round is this repo's only cost gate.
2. **The high-tier EST reprice.** Old print `~$1.0-1.3` understated exactly the runs this script
   exists to price. New print: `~$1.0-1.3 (non-story topic) / ~$1.55-2.25 (story topic)`.
   Derivation: base $1.0-1.3 (cost-reference; unverified against a measured informational high
   T4 — `e9466de1` presented informational and still logged $1.56, confounded by its story
   routing) + fiction architect tournament +$0.10-0.35 (measured $0.17/candidate; the BoN=4
   budget row is ultra-scoped, so the top of the range may not apply at high) + hero clips:
   1 × ≤$0.20 on the entitlement budget, up to 1-3 × ~$0.20 on the upfront-charged
   `motion_clips` path. **The floor is anchored to measurement, not arithmetic**: both
   story-topic T4s of 2026-09-06 logged $1.56 base / $1.76 with a hero clip (`e9466de1`,
   `df3de5bb`) — a $1.4 floor would under-book the ledger ~$0.16/job. Ceiling $2.25 is the
   arithmetic top.

**Pricing-page implication: none.** Operator-facing estimate in a QA script; user prices
unchanged.

## 2026-09-01 — A story persona, a runnable hero critic, and a gate that reads the whole video (cost-NEUTRAL by default, +$0.0002 on an opt-in flag)

**Files:** `scripts/story_judge.py` (`load_persona`, `--persona`), `scripts/acceptance_gate.py`
(`_sample_indices`, `_adversary_brief`, `--persona`), `hero_users/personas/nadia-story-listener.yaml`
(new), `tests/test_a_hero_persona_can_actually_judge.py`,
`tests/test_the_acceptance_gate_spans_the_whole_video.py`. PRs #171 + #172 (stacked).

**Per-unit $ delta: $0.00 on every existing caller; +$0.00006 to +$0.00019 per judged job when
`--persona` is passed.**

Written because this repo documents cost-neutral changes too — both preceding entries are
`(cost-NEUTRAL, $0)` — so a near-zero delta is the case these entries exist for, not an exemption.
The #172 cost lens found this entry missing; it was right.

**The default path is byte-identical.** Verified by comparing `build_prompt(...)` output across all
6 (family x promise) combinations between the base and head modules — all equal, matching SHA-256
prefixes — not by reading the comment that claims it.

**No new provider, model or call.** `story_judge.judge_job` makes the same **two** Gemini Flash
calls it always made (`classify` + `call_judge`); `--persona` changes only the prompt handed to the
second. `acceptance_gate.py` makes **zero** metered calls before and after — its externals are
ffprobe, ffmpeg, numpy/PIL and one Firestore read. `DEFAULT_JUDGE_MODEL` remains
`gemini-2.5-flash`, temperature 0.

**`--persona` prompt growth**, measured with `len(load_persona(name))` over every YAML in
`hero_users/personas/` against the 1179-char default `CRITIC_PERSONA`:

    maya-student   +206 tok    elena-ld  +211    marcus-technical +254
    aarav-audio    +328 tok    priya     +342    sofia-creator    +409
    nadia-story-listener +620 tok   (new in #171; the largest, +18% of one Flash prompt)

At Gemini 2.5 Flash input list price that is ~+$0.0002 per judged job for nadia — under two cents
per hundred jobs, on an opt-in flag. A hero-user review that is actually routed is worth more than
that.

**The frame-sampling change is $0 AND frame-count-neutral.** `_sample_indices` feeds
`_pixel_invariants`, which is local numpy/PIL — not a vision model. Even so the count is unchanged:
`len(head(n)) == len(base(n))` for all n in 1..240 (2814 frames either way). Head buys 100%
coverage at identical cost. The intermediate ceiling-stride commit was the only arm that moved the
number, and it moved it the wrong way — 90 fewer frames read across the range, i.e. "saving" money
by inspecting less, which is a gate weakening. Abandoned before merge. `_extract_frames` and its
ffmpeg invocation are untouched.

**Pricing-page implication:** none. This is internal QA tooling.

**Worth knowing for whoever optimises next:** `call_judge` sets `maxOutputTokens: 8000`; a response
that fills it costs ~$0.020 at output rates, roughly 100x the persona delta added here. Output is
the lever, not the brief. Measure real completion lengths before touching the input side.

## 2026-08-06 — Narration-sync instrument: does the picture follow the words? (cost-NEUTRAL, $0)

**Files:** `src/kitesforu_qa/harness/narration_alignment.py` (new),
`src/kitesforu_qa/harness/checks/narration_sync.py` (new), `scripts/narration_sync_audit.py`
(new), `tests/test_narration_alignment.py` (new), `harness/checks/__init__.py` (registration).

**Context:** the founder reported "whats shown on visuals and the audio dont match" on witness
`f6709ffc-1be9-4fb4-923e-1fd0bf0dbeb8`. Both existing gates PASS that job —
`video_sync.clips_beat_aligned` scores 61/61 = 1.00 and the pipeline-stamped
`visual.av_content_sync` reports 0 offenders with `median_offset_ms == max_offset_ms == 120` —
because both only ask whether a clip starts inside its own beat window, which placement
guarantees by construction. Four new axes measure against the caption cue track instead and all
four FAIL on that witness.

**Per-unit $ delta: $0.** Deterministic timing math over job docs the pipeline already writes
(T1 on the test-cost ladder). No LLM call, no VLM call, no provider call, no generation, no new
job created — `scripts/narration_sync_audit.py` is read-only and reuses existing artifacts, per
the reuse-before-generate rule. Firestore reads only, on the same docs other QA scripts already
read. No pricing-page implication.

**Cost story it improves:** the fleet-level defect (2.0 sentences per picture, 28% of cuts on a
speech boundary, 7423ms shown-vs-spoken lag, 22/38 jobs with a zero-duration clip) was
previously invisible, so paid image generations were being spent on visuals that land against
the wrong words — and 22/38 jobs paid to author at least one clip that never reached the screen.

## 2026-07-25 — Fleet Drift Sentinel severity/denominator hardening (cost-NEUTRAL, $0)

**Files:** `scripts/fleet_drift_sentinel.py`, `tests/test_fleet_drift_sentinel.py`, README.

**Context:** closes the three review blockers on the sentinel: (1) directionality-aware
severity (bad-signal collapse = improvement → INFO, never exit 1; bad-signal + cost spikes →
CRITICAL) plus an expected-changes ack file (`scratch/reports/drift/ack.json`); (2)
applicability denominators (motion/video_url over clip-bearing jobs only — kills the
QA-campaign false-positive class); (3) cost-spike gating (mean/p95 >= 2.5x → CRITICAL exit 1)
+ max-vs-prior-p95 single-job-burn outlier channel, dilution limit documented honestly.

**Per-unit $ delta: $0.** Pure detection-logic change over the same projected reads; no new
LLM/API/generation call. The IMPROVED cost story: fleet-wide cost burns now gate the deploy
round instead of rotting in an unread report. No pricing-page implication.

## 2026-07-25 — Fleet Drift Sentinel (cost-NEUTRAL, $0)

**Files:** `scripts/fleet_drift_sentinel.py` (new), `tests/test_fleet_drift_sentinel.py` (new),
README section.

**Context:** standing dark-feature detector born from the 2026-07 motion incident (zero jobs
surfaced parallax/kenburns for ~2 days and nothing alerted; the visual gate hard-failing ~100%
of shorts was itself an unread alarm). Trailing-vs-prior-window prevalence battery over
`podcast_jobs` + `writeups` with collapse/spike/gate-meta detection, transition-date bisection,
and deploy-revision correlation.

**Per-unit $ delta: $0.** No LLM/judge/generation call anywhere — Firestore field PROJECTIONS
(`.select`, never full docs) over data the pipeline already wrote, plus optional
`gcloud run revisions list` (free API reads). Read-only by construction (Tenet 9); exit code 1
on CRITICAL findings lets it gate a deploy round at zero verification spend. No pricing-page
implication.

## 2026-07-09 — Measured Quality Engine: EPISODES + COURSES extension (cost-NEUTRAL)

**Files:** `src/kitesforu_qa/harness/quality_matrix.py`, `scripts/quality_matrix.py` (new
`--content-class episodes` mode + `resolve_audio`), `tests/test_quality_matrix_episodes.py` (new),
`tests/test_quality_matrix_episodes_cli.py` (new)

**Context:** the Measured Quality Engine (PR #55/#56) only ever scored 9:16 SHORTS via the fixed
8-axis rubric — EPISODES (16:9/audio podcasts) and COURSE modules (corporate training; a course
episode IS a `podcast_jobs` doc stamped `parent_type=='course'`) were a total measurement blind
spot. Extended (not forked): a new `detect_content_class`/`score_episode_or_course` path reuses the
harness's existing GENERAL check battery (`battery.run_scorecard`, 138 checks across structure/
content/audio-mix/cost-correctness/visual-images/video-sync/music-sfx) instead of inventing a
parallel rubric, plus a check-level aggregator/ranker (`aggregate_all_checks`,
`rank_systematic_check_failures`, `aggregate_all_dimensions`) analogous to the short engine's
axis-level one. The short 8-axis path (`score_all`/`rank_systematic_weaknesses`/
`render_backlog_markdown`) is untouched — verified byte-identical behavior via the existing test
suite (511/511 pre-existing tests still pass) plus a new pin
(`test_main_default_content_class_is_short_unchanged`).

**Per-unit $ delta: $0.** No new LLM/VLM/judge call — every check in the general battery is
deterministic Python over the job doc (+ locally-resolved audio/video via `gsutil`, same technique
`resolve_video` already used). The $0 baseline run (`--content-class episodes --query-recent-days
14`, no new jobs) scores EXISTING completed episode/course jobs only. No pricing-page implication.

## 2026-07-08 — Measured Quality Engine: scorer calibration fixes (cost-NEUTRAL)

**Files:** `src/kitesforu_qa/scorecard/config.py`, `src/kitesforu_qa/scorecard/axes.py`,
`src/kitesforu_qa/scorecard/signals.py`, `src/kitesforu_qa/harness/quality_matrix.py`,
`scripts/quality_matrix.py`

**Context:** validated the $0 Measured Quality Engine baseline (QUALITY_BACKLOG.md, PR #55)
before acting on its findings. Found axis 8 (cost_safety) applied one flat $0.10 cap to every
`quality_tier`, when the tier system itself targets low ~$0.025, medium ~$0.15, high ~$1.0-1.3,
ultra "flagship headroom" — guaranteeing every non-low-tier job would fail the axis by
construction, not because it overspent. Fixed with a tier-aware cap table
(`cfg.cost_cap_usd_by_tier`). Also found the aggregate ranking (`rank_systematic_weaknesses`)
treated a self-declared non-authoritative `proxy=True` score (substance_novelty's $0
research-grounding heuristic when `--enable-judge` is off) identically to a fully-measured axis —
fixed by excluding majority-proxy axes from the ranked list into a new, honestly-labeled section.

**Per-unit $ delta: $0.** This is a SCORER/measurement-tool calibration fix only — no change to
any LLM/TTS/provider call, no new judge enabled by default, no pipeline behavior touched. The
$0 baseline re-run (query-recent-7d, no new jobs) used to validate the fix is itself $0 (existing
completed jobs, re-scored; no generation). No pricing-page implication.

## 2026-07-06 — SHORT SCORECARD axis 3 (visual truth): real VLM wired, ¢-cheap, OFF by default

**Files:** `src/kitesforu_qa/scorecard/vlm.py` (new), `src/kitesforu_qa/scorecard/axes.py`,
`scripts/short_scorecard.py`, `pyproject.toml` (new `vlm` extra: `openai`, `anthropic`)

**Context:** PR #52 shipped the 8-axis scorecard with axis 3 (VISUAL TRUTH, floor 90) fully
speced but its VLM dependency-injected and default OFF (`enable_vlm=False` → an honest
"needs-VLM" null). This closes that gap with a concrete, provider-agnostic photo-vs-illustration
VLM — the axis that catches the "Pixar-labeled-photoreal lie" a heuristic can't see.

**Change:** `--vlm` on `scripts/short_scorecard.py` (renamed from the unwired `--enable-vlm`) now
wires `kitesforu_qa.scorecard.vlm.photo_vs_illustration_vlm_fn` — for each beat the job doc labels
photoreal, ffmpeg-extracts a 512px-downscaled still (from the already-downloaded rendered video at
the beat's timestamp, or the beat's own stored asset as a fallback) and asks a cheap vision LLM a
strict photo-vs-illustration question. Provider-agnostic per Tenet 1: tries Gemini flash → OpenAI
gpt-4o-mini (`detail: "low"`) → Anthropic Claude Haiku 4.5, in ascending $/call order, whichever has
a live API key; bounded retries (2/provider) + a 20s per-call timeout; a single beat's
extraction/VLM failure degrades that beat to "unknown" (fail-open), never a crash or a fake pass.

**Per-unit $ delta:** **default is still $0** — `--vlm` is opt-in (default OFF preserves today's
null). When enabled: ~$0.001/photoreal beat (a downscaled still + ~150 output tokens on the cheapest
available provider) — e.g. a typical 5-photoreal-beat short costs ~$0.005 for the whole axis. This is
a T2 cheap-judge tier per the test-cost-ladder; no pricing-page impact (internal QA verification
spend only, not a product-facing cost).

## 2026-07-02 — Test-cost-ladder: verification defaults to CHEAP (cost-SAVING)

**Files:** `scripts/create_verification_job.sh` (new), `scripts/canary_loop.py`,
`src/kitesforu_qa/integrations/kitesforu_api.py`, `src/kitesforu_qa/cli.py`

**Context:** June 2026 GCP audit — ~248 full-price verification episodes ≈ $250 (30% of the
month's bill) were generated just to check fixes.

**Change:** every job-creating path in this repo now defaults to the cheapest real pipeline
run (test-cost-ladder T3):
- `KitesForUClient.create_job`: `duration_min` 10 → **0.167** (10s), adds
  `quality_tier="low"` + `skip_clarifier=True` defaults (~**$0.025/job** vs ~$1.50+ for a
  10-min medium job — ~60× cheaper per call).
- `kqa e2e --duration` default 10 → 0.167 (float).
- `canary_loop.py` execute body: `quality_tier` defaults `"low"` (env `CANARY_QUALITY_TIER`
  to escalate), `wants_visuals` defaults off (env `CANARY_WANTS_VISUALS=true`). Canary
  per-run ≈ $0.15 → **≈ $0.03**; at the 30-min loop cadence ≈ $7/day → **≈ $1.4/day**.
- New sanctioned creator `scripts/create_verification_job.sh`: T3 defaults; T4 escalation
  (tier medium/high, visuals, duration > 0.5 min) refuses without a fresh founder ack file
  (`.claude/FOUNDER_SPEND_ACK`, 60-min validity).

**Per-unit $ delta:** verification job cost 6–60× DOWN by default. No pricing-page impact
(internal QA spend only). Escalation to real-price canaries remains possible, deliberately,
with founder ack — see `.claude/rules/test-cost-ladder.md`.
