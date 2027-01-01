#!/bin/bash
# create_verification_job.sh — the ONE sanctioned way to create a pipeline-verification job.
# Test-cost-ladder T3: cheapest real end-to-end run (~$0.025) — 10s, quality_tier=low,
# no visuals, no clarifier. Escalation to T4 (medium/high/visuals/long/paid video) requires the
# founder ack file (see .claude/rules/03-money.md).
#
# Usage:
#   ./create_verification_job.sh                          # 10s low-tier audio job (~$0.025)
#   ./create_verification_job.sh --topic "b-trees" --wait # + poll until done
#   ./create_verification_job.sh --tier medium --visuals  # T4 — needs FOUNDER_SPEND_ACK
#   ./create_verification_job.sh --short --duration 1.0 --wait  # born-short (9:16), 60s
#     — verifies the short-form craft (wpm band, caption dwell); duration>0.5 ⇒ needs ACK
#   ./create_verification_job.sh --tier high --duration 2.0 --motion-clips 3  # T4 paid video — needs ACK
#     --paid-stills on|off  (default on WITH --motion-clips: ALSO buys 3 paid stills at --tier low,
#                            4 at any other tier; `off` buys clips only; rejected without --motion-clips)
#   ./create_verification_job.sh ... --on-behalf-of user_…  # a Clerk USER ID owns the job (default:
#                                                           # test_user_e2e, invisible to the founder)
#   ./create_verification_job.sh ... --dry-run            # print the request and its estimate; no auth, no POST, $0
#   ./create_verification_job.sh --short ... --end-cta all  # the opt-in ending (like, subscribe, share, comment, or
#                                                          # a comma list of them), sent as body.end_cta
#   ./create_verification_job.sh ... --say "Ngozi=nuh-GOH-zee; Siobhan=shiv-AWN"  # how names are said, sent as
#                                                          # body.pronunciations
#   ./create_verification_job.sh --course --on-behalf-of user_…  # the smallest COURSE the api accepts (POST
#     /v1/courses): 2 episodes x --duration. It takes --topic --duration --tier --style --language, the owner
#     flags and --dry-run, and refuses every other flag, --wait included (read GET /v1/courses/<id>/status).
#     It takes --tier low or medium (the course door runs no episode above medium). Each episode is priced and
#     gated at --tier AND at medium (the course door stores the asked tier from kitesforu-api #911 on, none
#     before it), with the paid stills a real owner's episode may buy, so it needs the ACK. It refuses any owner
#     but a user_… id: each episode is created on the owner's behalf, and the creation gate is expected to refuse
#     an owner Clerk has no email for (the key's own identity, any test_… id). It prices
#     through the workers tree, as a purchase does.
#   ./create_verification_job.sh --class --on-behalf-of user_…  # the smallest CLASS the api accepts (POST /v1/classes:
#     a K-12 class at Grade 5, 3 lessons x --duration, 3 questions each, autopilot), then its one trigger, POST
#     /v1/classes/<id>/curriculum/generate: in autopilot the syllabus worker starts the lessons itself. It takes
#     --topic --duration --style --language, the owner flags and --dry-run. Each lesson runs at medium (the class door
#     stores no tier) and is priced as a course episode is, through the workers tree, and the syllabus and quiz LLM
#     calls from their measurements and the code's caps; the cover's calls are NOT priced, so it needs the ACK. Like
#     --course, it refuses any owner but a user_… id: the orchestrator creates each lesson on the owner's behalf.
#   ./create_verification_job.sh --writeup                    # the smallest WRITEUP (POST /v1/writeups, one format,
#     linkedin_post), then POST /v1/writeups/<id>/generate. It takes --topic, --language, --writeup-format, --writeup-instructions, the owner flags and --dry-run. It runs
#     at medium, its research and generate calls are priced from the booked writeups, and the cover's calls are NOT,
#     so it needs the ACK. --class refuses a --topic under 3 characters, and --writeup one under 3 once its spaces
#     are stripped, as their first workers count them.
#   ./create_verification_job.sh --course-video-export <course_id> --on-behalf-of user_…  # POST
#     /v1/courses/<course_id>/continuous-video with no body, as the course's owner: one video stitched from the
#     lesson masters the course already rendered. Compute only and zero credits, but NOT priced (this script carries
#     no Cloud Run rate), so it needs the ACK. The api answers 409, nothing queued, unless 2 or more lessons have a
#     video master. It takes the owner flags and --dry-run.
#   ./create_verification_job.sh --scorm-export <class_id> --on-behalf-of user_…  # POST
#     /v1/classes/<class_id>/export/scorm with {} (the request model's defaults), as the class's owner: the class
#     zipped as a SCORM package by the lms-export worker. Compute only, charged in credits, NOT priced (no Cloud Run
#     rate here), so it needs the ACK. The api answers 400, nothing charged, unless the class is completed or partial.
#     It takes the owner flags and --dry-run, and is read back on GET /v1/scorm/packages/<package_id>.
#   Each of these four refuses --wait and every flag its request cannot carry, and after the POST reads back what
#   the api STORED (GET <its read route>, printed as its status URL).
#   ./create_verification_job.sh --through-intake --topic "<the idea, as a person types it>" \
#       --on-behalf-of test_… --on-behalf-of-email <an address the creation gate allows> --intake-record <file.json>
#     — a piece made the way a person makes one on the Creation Canvas (scripts/verification_intake.py): GET
#     /v1/me/free-trial-status (the owner's trial, recorded; an exhausted one stops the run before any spend), POST
#     /v1/create/understand (the questions, the brief card, the wait), no answer (the person keeps every recommended
#     option), then POST /v1/create/execute with what an untouched Create sends. The api plans the piece from the
#     brief, so its length is the brief's: say it in the idea ("a 30-second ..."). It is priced at --duration minutes
#     (default 0.5, a free account's longest) and the quality the person picks (--tier; untouched sends none, which the
#     api runs as medium, so the default run needs the ACK), and it stops before Create on a brief longer than that
#     or not a short or an episode, or one that turns pictures on when they were not priced. --notes-file <text> is what the person pasted beside the idea, --first-answer "<words>" their own words for the first question, and --no-music their
#     music switch turned off. It also takes --topic --duration --tier --language --wait --intake-record, the owner
#     flags and --dry-run. A real run needs --intake-record: the file it writes holds the questions asked, the brief
#     card, the answers sent and the wait of each step, and with --wait the wait to the finished piece. A test_… owner
#     has no Clerk email, so the creation gate reads the address from --on-behalf-of-email.
#
# The estimate is computed FROM the body that is sent. A purchase (clips, stills, relimage bases,
# character plates) is priced by the kitesforu-workers functions that select and price it, at origin/main
# (KFU_WORKERS_REPO, or WORKERS_SRC=<tree>/src), imported under the workers venv's python
# (KFU_WORKERS_PYTHON, default <KFU_WORKERS_REPO>/.venv/bin/python).
# After a T4 POST the script reads back what the api STORED and fails if it is less than asked. An intake run is not read
# back: it can be priced only at low or medium, and the api lowers only what is above medium.
# Exit codes, in three classes, so a retry can never buy a job twice:
#   NOTHING WAS CREATED: 1 usage, pricing or auth refusal, or the api REJECTED the request (HTTP 4xx)
#                        · 2 bad --on-behalf-of · 3 the founder ACK is needed
#   A JOB MAY EXIST:     8 the POST's outcome is unknown (transport failure or timeout, HTTP 5xx, or no
#                        job id in the reply), OR the script stopped for a reason it did not explain once the
#                        POST had gone out (a failing command, or SIGTERM/SIGHUP/SIGINT). An owner short on
#                        CREDITS lands here too: the api answers that refusal with HTTP 500, not a 4xx.
#                        A class or writeup whose generation trigger's outcome is unknown is here too: the draft
#                        exists (its id is printed) and its generation MAY have started. So is a --through-intake
#                        run whose Create went out and did not answer with a job, or whose runner stopped unexplained.
#                        (A --through-intake run that stops before Create, or whose Create the api refused, is exit 1:
#                        no job, though the intake's own model calls were spent.)
#                        Check the owner's library before re-running.
#   THE JOB WAS CREATED (its id is printed): 0 ok · 4 --wait ran out (NOT a result) · 5 ended with
#                        nothing to grade, or a course whose curriculum generation did not start, or a class or
#                        writeup whose generation trigger the api refused (a $0 draft; nothing charged)
#                        · 6 the api stored LESS than asked (a class, writeup or export: other than sent)
#                        · 7 the stored request could not be read · 9 its status could not be read while waiting
#   A signal BEFORE the POST exits 128+N, the shell's own convention: nothing was sent.
#
# Auth: TEST_API_KEY env var, or fetched from Secret Manager (kitesforu-dev).

set -euo pipefail

API_BASE="${API_BASE:-https://kitesforu-api-m6zqve5yda-uc.a.run.app}"
ACK_FILE="/Users/vikrantbhosale/gitprojects/kitesforu/.claude/FOUNDER_SPEND_ACK"
HERE="$(cd "$(dirname "$0")" && pwd)"

# ONE EXIT TRAP. It removes the temporary workers tree, and once the POST has gone out it makes every exit
# that did not explain itself say whether a job exists AND exit 8, so no path after the POST can leave a caller
# guessing whether a retry buys the job twice (#175 round-5 code critic F3, latency L3). A deliberate exit
# calls `finish`, which marks it explained.
#
# THE CODE FOLLOWS THE STATE, NOT THE FAILING COMMAND (#175 round-6 critic F1). The trap used to `return 0`,
# and an EXIT trap that does not call `exit` leaves the status alone. So an unexplained `set -e` stop after the
# POST kept the failing command's own code: a `sleep` that exited 1, 2 or 3, or `job_status.py` exiting 1, read
# as "NOTHING WAS CREATED" to a caller keying on the classes, while stderr said "do not re-run". It is exit 8
# now, the "a job MAY exist" class, whatever stopped it.
#
# A SIGNAL IS A STOP TOO. On SIGTERM or SIGHUP, `$?` inside the EXIT trap is the last command's status, so a
# --wait ended by a tool timeout or a closed terminal said nothing at all. TERM, HUP and INT are trapped, named
# and routed through the same exit. The wait's sleep runs in the background under `wait`, so a signal is acted
# on at once rather than after the sleep, and the trap stops that sleep.
WORKERS_TREE=""
POST_STATE="unsent"   # unsent | sent (outcome unknown) | rejected (HTTP 4xx) | created (JOB_ID known)
JOB_ID=""
NOUN="job"            # what the POST creates: a podcast "job", a "course", a "class"... (JOB_ID is its id)
EXPLAINED="false"
SIGNALLED=""
SLEEP_PID=""
RUNNER_PID=""
# A --through-intake run that waits: once its wait has begun, every way the script ends writes into the intake record
# how the wait ended and how long it was from Begin (verification_intake.py record-finish), here in the one trap.
INTAKE_RECORD=""
NOTES_FILE=""
NO_MUSIC=""
FIRST_ANSWER=""
INTAKE_WAIT_BEGAN=""
finish() { EXPLAINED="true"; exit "$1"; }
on_exit() {
  local rc=$?
  trap '' TERM HUP INT   # a second signal must not end the script before it has said what was bought
  # `|| true`: a failing cleanup must not end the trap (errexit applies inside it) before the `exit 8` below.
  [[ -n "$SLEEP_PID" ]] && { kill "$SLEEP_PID" 2>/dev/null || true; }
  if [[ -n "$RUNNER_PID" ]]; then
    # It stops before Create, or waits for the reply to the Create it sent; its exit code says which.
    local runner_rc=0
    echo "Stopping: if Create was sent, its reply is waited for (up to 2 minutes), so the $NOUN it bought is named." >&2
    kill "$RUNNER_PID" 2>/dev/null || true
    wait "$RUNNER_PID" 2>/dev/null || runner_rc=$?
    case "$runner_rc" in
      0)  JOB_ID=$(record_value 'd["job_id"]') && POST_STATE="created" ;;
      10) POST_STATE="rejected" ;;
    esac
  fi
  [[ -n "$WORKERS_TREE" ]] && { rm -rf "$WORKERS_TREE" || true; }
  [[ -n "$INTAKE_WAIT_BEGAN" ]] && { python3 "$HERE/verification_intake.py" record-finish "--record=$INTAKE_RECORD" \
    "--exit-code=$rc" "--last-status=${LAST_STATUS:-}" "--video-expected=${VIDEO_EXPECTED:-no}" >/dev/null 2>&1 || true; }
  [[ "$EXPLAINED" == "true" ]] && return 0
  (( rc != 0 )) || [[ -n "$SIGNALLED" ]] || return 0
  local why="exit $rc"
  [[ -n "$SIGNALLED" ]] && why="SIG$SIGNALLED"
  case "$POST_STATE" in
    sent)    echo "Stopped ($why) after the POST went out: a $NOUN MAY exist. Check the owner's library before re-running." >&2
             exit 8 ;;
    created) echo "Stopped ($why): $NOUN $JOB_ID WAS created. Do not re-run to retry it; read it instead." >&2
             exit 8 ;;
  esac
  return 0
}
on_signal() { SIGNALLED="$1"; exit "$2"; }
trap on_exit EXIT
trap 'on_signal TERM 143' TERM
trap 'on_signal HUP 129' HUP
trap 'on_signal INT 130' INT
# The kitesforu-workers checkout whose origin/main prices a purchased clip or still: its own
# selector and catalog, read from a temporary `git archive`, never from the working tree (a lane's
# feature branch is not what serves). Read when the job buys clips, and for every --course and --class (their
# episodes and lessons may buy paid stills). Same root as ACK_FILE.
WORKERS_REPO="${KFU_WORKERS_REPO:-/Users/vikrantbhosale/gitprojects/kitesforu/kitesforu-workers}"
# THE INTERPRETER THAT IMPORTS THE PRODUCER IS THE PRODUCER'S. Pricing imports workers.*, so it needs the
# workers dependencies; it used to run under whichever python3 was first on PATH, and a bare PATH refused
# every purchase with "No module named 'google'" (#175 round-5 design D3). Checked before it is used.
WORKERS_PY="${KFU_WORKERS_PYTHON:-$WORKERS_REPO/.venv/bin/python}"

TOPIC="pipeline verification"
DURATION="0.167"          # 10 seconds — the enforced API minimum
TIER="low"
# STYLE IS CONTRACT-REQUIRED — the api's CreateJobRequest has no default (round-2 critic on
# PR #173 proved an omitted key 422s: openapi.json required = ['topic','duration_min','style']),
# so every client manufactures one and this script must too.
#
# ⚠️ BUT A STYLE IS NOT INERT. It flows into context discovery as `content_domain`. Before
# schemas 2.81.0 an "Explainer" default silently DISCARDED the classifier's own genre — job
# `e9466de1` (2026-09-06): a $1.56 --tier high T4 asked for a mystery story, this default flipped
# it to educational, the architect planned a segment_plan, and the Veo entitlement planned ZERO
# beats — the harness defeated the very premium behaviour the spend was buying. 2.81.0's
# UMBRELLA_ALIAS_KEYS now makes mode words ("explainer"/"storytelling") YIELD to a specific
# classifier genre, so the default below is defused for that failure — but representativeness is
# still yours to choose: **pass --style matching the topic on any T4 whose routing you are
# testing** ("Storytelling" for fiction, etc.). The defaults can quietly defeat the thing you
# meant to test; this one did.
STYLE="Explainer"   # API style enum: Explainer|Storytelling|Interview|... ("conversation" was removed)
LANGUAGE="en-US"    # --language <bcp47>: the SPOKEN language. Was hardcoded to en-US in the body,
                    # so this script — the tool everyone verifies with — could not create a
                    # non-English job AT ALL. Measured 2026-08-15 on the full podcast_jobs
                    # collection (n=4079): 3645 en-US and ZERO non-English jobs after 2026-05-02.
                    # A defect no verification tool can express is a defect nobody re-tests.
FORMAT=""           # optional API format (drama|panel|...) — forces multi-speaker casting at T3 cost
SHORT="false"       # --short: born-short vertical Social Short (short_video: true)
WRITEUP_FORMAT=""   # --writeup-format <name>: a writeup in another format than the smallest (blog_post, study_notes…)
WRITEUP_INSTRUCTIONS=""  # --writeup-instructions <text>: said to the writeup's writer
SOURCE_WRITEUP=""   # --source-writeup <wrt_id>: simulate a writeup→podcast CONVERSION so the
                    # visuals path can ADOPT that writeup's already-authored grounded figures
                    # (C3-4). Needs a writeup that HAS figures — check
                    # formats_generated[fmt].figures, not "content" (no such key).
VISUALS="false"
WAIT="false"
ON_BEHALF_OF=""
ON_BEHALF_OF_EMAIL=""   # --on-behalf-of-email: the ADDRESS (the api reads it from its own header)
SHORT="false"       # born-short: short_video=true → 9:16, single-voice, intro/outro suppressed
CONTENT_RATING=""   # optional maturity dial: g|pg|pg_13|r (exercises ENABLE_CONTENT_MATURITY end-to-end)
SAY=""              # --say "name=respelling; …": how names are said, sent as body.pronunciations
END_CTA=""          # --end-cta like,subscribe,share,comment|all: the opt-in video ending, sent as body.end_cta
MOTION_CLIPS="0"    # --motion-clips N (0-3): PURCHASED paid video clips, sent as visual_options.motion_clips.
                    # The ONLY way to exercise the purchased-motion arm (`paid_opt_in` in veo_hero), where
                    # the clip ranking, the figure rule and first_heroes all act. Before this flag no
                    # verification job could reach it (2026-09-11, workers #3116).
DRY_RUN="false"     # --dry-run: print the POST URL, headers, body and estimate, then exit 0 before any request.
PAID_STILLS="on"    # --paid-stills on|off: with --motion-clips, buy paid stills too (on) or clips only
                    # (off). How many, and why, is decided beside the body: verification_job.py.
PAID_STILLS_GIVEN="false"  # set when --paid-stills is passed explicitly (validated below)
# What the run creates: a podcast; --course, the smallest course (verification_job.py course-plan); --class, --writeup,
# --course-video-export <course_id> or --scorm-export <class_id>, each the smallest request its door accepts
# (verification_flows.py plan).
MODE="podcast"
MODE_FLAG=""        # the flag that chose MODE, for the messages that name it
TARGET_ID=""        # the course or class an export acts on
GIVEN=()            # every --flag passed, so a mode can refuse the ones its request cannot carry
set_mode() {        # set_mode <mode> <its flag>
  if [[ "$MODE" != "podcast" && "$MODE" != "$1" ]]; then
    echo "$MODE_FLAG and $2 are two different runs: pick one. Nothing was sent." >&2
    exit 1
  fi
  MODE="$1"; MODE_FLAG="$2"
}
# A flag that takes a value refuses a missing value, and a value that is itself a flag: `--topic --dry-run` would
# otherwise read --dry-run as the topic and send the run the dry run was meant to rehearse, and a flag left last
# would end the script on bash's own unbound-variable error, which the EXIT trap turns into exit 0.
require_value() {   # require_value <flag> [<the words after it>...]
  if [[ $# -lt 2 ]]; then
    echo "$1 needs a value. Nothing was sent." >&2
    exit 1
  fi
  if [[ "$2" == -* ]]; then
    echo "$1 needs a value, not the flag $2. Nothing was sent." >&2
    exit 1
  fi
}

while [[ $# -gt 0 ]]; do
  [[ "$1" == --* ]] && GIVEN+=("$1")
  case "$1" in
    --topic)    require_value "$@"; TOPIC="$2"; shift 2 ;;
    --duration) require_value "$@"; DURATION="$2"; shift 2 ;;
    --tier)     require_value "$@"; TIER="$2"; shift 2 ;;
    --style)    require_value "$@"; STYLE="$2"; shift 2 ;;
    --language) require_value "$@"; LANGUAGE="$2"; shift 2 ;;
    --format)   require_value "$@"; FORMAT="$2"; shift 2 ;;  # drama|panel — exercises multi-voice casting cheaply
    --short)    SHORT="true"; shift ;;   # Social Short path (9:16, kinetic captions, assembly)
    --visuals)  VISUALS="true"; shift ;;
    --visuals-auto) VISUALS="auto"; shift ;;  # T3-SAFE: send NEITHER wants_visuals nor
                    # visuals_opt_out, so the worker's non-fiction $0 auto-default applies
                    # (deterministic diagrams/cards, NO paid images). Use this to exercise the
                    # visual PLANNING path — info-figure routing, figure adoption — without
                    # tripping the T4 paid-visuals gate. `--visuals` remains T4 (real images).
                    # FICTION-BLIND: the fiction path refuses video without an opt-in
                    # (`video_skip_reason: fiction_or_undetermined_no_opt_in`), so this arm
                    # never exercises fiction video. Use `--visuals` for a story ask.
                    #
                    # It renders only once the job's non-fiction BLUEPRINT exists when the stage
                    # decides: `stages/visuals/flags.py::_is_nonfiction` fails SAFE to fiction
                    # without one, so the stage logs
                    #   "story_visuals: blueprint never completed"
                    #   "story_visuals: skip — not opted in and (opted out or not non-fiction)"
                    # and renders nothing. That skip is BY DESIGN (no spend on an undetermined
                    # job) — do not "fix" the gate. Note the persisted doc afterwards may report
                    # _is_nonfiction=True, which makes it LOOK like an ordering race; it is not,
                    # the blueprint simply did not exist at decision time.
                    # A 10s run logged this skip on its first visuals pass on 2026-08-18, yet its
                    # stored doc, like 75 of the 77 stored 10s non-short jobs since 2026-08 that
                    # sent neither visuals key, has a blueprint and a video, so the default
                    # duration is not refused. A longer --duration gives the blueprint more time
                    # to exist before that decision (>0.5 needs the ACK file).
    --content-rating) require_value "$@"; CONTENT_RATING="$2"; shift 2 ;;  # g|pg|pg_13|r — sets body.content_rating
    --say) require_value "$@"; SAY="$2"; shift 2 ;;  # name=respelling; more joined by a semicolon
    --end-cta) require_value "$@"; END_CTA="$2"; shift 2 ;;  # like,subscribe,share,comment|all — sets body.end_cta
    --motion-clips) require_value "$@"; MOTION_CLIPS="$2"; shift 2 ;;  # 0-3 purchased Veo clips — T4, needs the ACK
    --paid-stills)  require_value "$@"; PAID_STILLS="$2"; PAID_STILLS_GIVEN="true"; shift 2 ;;  # on|off — requires --motion-clips 1-3
    --dry-run)  DRY_RUN="true"; shift ;;
    --course)   set_mode course --course; shift ;;
    --through-intake) set_mode intake --through-intake; shift ;;
    --notes-file) require_value "$@"; NOTES_FILE="$2"; shift 2 ;;  # text pasted beside the idea (--through-intake)
    --first-answer) require_value "$@"; FIRST_ANSWER="$2"; shift 2 ;;  # the person's own words for the first question
    --no-music) NO_MUSIC=true; shift ;;  # the person turned music off (--through-intake)
    --intake-record) require_value "$@"; INTAKE_RECORD="$2"; shift 2 ;;  # where a --through-intake run writes its record
    --class)    set_mode class --class; shift ;;
    --writeup)  set_mode writeup --writeup; shift ;;
    --writeup-instructions) require_value "$@"; WRITEUP_INSTRUCTIONS="$2"; shift 2 ;;
    --writeup-format) require_value "$@"; WRITEUP_FORMAT="$2"; shift 2 ;;  # --writeup: another format than the smallest
    # The id is the next word unless that word is a flag: `--course-video-export --dry-run` must never read
    # --dry-run as the id and send the POST the dry run was meant to rehearse. A missing id is refused at the plan.
    --course-video-export|--scorm-export)
                if [[ "$1" == --scorm-export ]]; then set_mode scorm-export "$1"; else set_mode video-export "$1"; fi
                if [[ $# -gt 1 && "$2" != -* ]]; then TARGET_ID="$2"; shift 2; else shift; fi ;;
    --wait)     WAIT="true"; shift ;;
    --source-writeup) require_value "$@"; SOURCE_WRITEUP="$2"; shift 2 ;;  # C3-4: verify figure ADOPTION from a writeup
    --on-behalf-of) require_value "$@"; ON_BEHALF_OF="$2"; shift 2 ;;  # a CLERK USER ID (user_…/test_…), NOT an email.
                    # VISIBILITY (2026-08-28): the default test_user_e2e's jobs NEVER render in the
                    # signed-in Playwright library (different account). A job that must be OBSERVED
                    # on the beta surface needs --on-behalf-of <the browser test account's user_… id>.
    --on-behalf-of-email) require_value "$@"; ON_BEHALF_OF_EMAIL="$2"; shift 2 ;;  # the ADDRESS, sent as X-On-Behalf-Of-Email
    # Print the header comment block: every line up to the first that is not a comment, minus the
    # shebang. A fixed `head -12` was a duplicated constant coupled to the header's length, and
    # two new header lines pushed `--dry-run`, the short-form caveat and `Auth:` out of the help
    # (qa #175 round-1 code critic and design).
    -h|--help)  sed -n '1d;/^#/!q;p' "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 1 ;;
  esac
done
# A class, writeup or export is one of verification_flows.py's flows; a podcast and a course are not.
FLOW=""
case "$MODE" in class|writeup|video-export|scorm-export) FLOW="$MODE" ;; esac

# ---- Duration: a number of minutes, or nothing below means anything ------------------------
# A non-numeric value used to reach the clip warning first ("for a 0s episode") and die later at the
# payload build (qa #175 round-2 code critic). Refuse it here, once.
[[ "$DURATION" =~ ^([0-9]+(\.[0-9]*)?|\.[0-9]+)$ ]] || { echo "--duration must be a number of minutes (e.g. 0.167, 2.0), got: '$DURATION'" >&2; exit 1; }

# ---- --course takes only what a course request carries ------------------------------------------
# Every other flag shapes a podcast body or polls a podcast's /status, so with --course it would do nothing:
# refused here, before anything is planned or sent (the same rule as --paid-stills without clips below).
if [[ "$MODE" == "course" ]]; then
  _podcast_only=()
  [[ "$WAIT" == "true" ]] && _podcast_only+=("--wait")
  [[ "$VISUALS" == "true" ]] && _podcast_only+=("--visuals")
  [[ "$VISUALS" == "auto" ]] && _podcast_only+=("--visuals-auto")
  [[ "$MOTION_CLIPS" != "0" ]] && _podcast_only+=("--motion-clips")
  [[ "$PAID_STILLS_GIVEN" == "true" ]] && _podcast_only+=("--paid-stills")
  [[ "$SHORT" == "true" ]] && _podcast_only+=("--short")
  [[ -n "$FORMAT" ]] && _podcast_only+=("--format")
  [[ -n "$CONTENT_RATING" ]] && _podcast_only+=("--content-rating")
  [[ -n "$END_CTA" ]] && _podcast_only+=("--end-cta")
  [[ -n "$SAY" ]] && _podcast_only+=("--say")
  [[ -n "$SOURCE_WRITEUP" ]] && _podcast_only+=("--source-writeup")
  if (( ${#_podcast_only[@]} > 0 )); then
    echo "--course does not take ${_podcast_only[*]}: a course request carries only the topic, the episode duration," >&2
    echo "the tier, the style, the language and the owner. Nothing was sent. To follow a course, read" >&2
    echo "GET /v1/courses/<course_id>/status (the --wait loop reads a podcast's)." >&2
    exit 1
  fi
  # The orchestrator creates each episode with SERVICE_API_KEY and X-On-Behalf-Of alone, so the api looks the owner's
  # email up in Clerk (dependencies.get_current_user_full). The key's own identity and test_* ids have none there, and
  # the creation gate (auth/access_gate.py) refuses an empty email while its `denied` list holds "*". Expected from
  # the code and the current gate config; not observed on a live course.
  if [[ "$ON_BEHALF_OF" != user_* ]]; then
    echo "--course needs --on-behalf-of <user_…>: each episode is created on its owner's behalf, and the creation gate" >&2
    echo "is expected to refuse an owner with no Clerk email, which the key's own identity and test_… ids are (from" >&2
    echo "the code and the current gate config; not observed on a live course). Nothing was sent." >&2
    exit 1
  fi
fi

# ---- --class, --writeup and the two exports take only what their request carries -------------------------------
# Each names the flags it takes, and any other flag passed would do nothing to its request: refused here, before
# anything is planned or sent. --tier is one: neither the class nor the writeup door has a tier field (each runs at
# medium), and an export sends no field of its own.
_takes=""
case "$MODE" in
  class)        _takes="--class --topic --duration --style --language"
                _carries="the topic, the lesson duration, the style, the language and the owner" ;;
  writeup)      _takes="--writeup --topic --language --writeup-format --writeup-instructions"
                _carries="the topic, the language, the format and the instructions given, and the owner" ;;
  video-export) _takes="--course-video-export"
                _carries="the course id and the owner" ;;
  scorm-export) _takes="--scorm-export"
                _carries="the class id and the owner" ;;
  intake)       _takes="--through-intake --topic --notes-file --no-music --first-answer --duration --tier --language --wait --intake-record"
                _carries="the idea and its notes, the music choice, the first answer, the longest length priced, the quality and language the person picks, and the owner" ;;
esac
if [[ -n "$_takes" ]]; then
  _takes="$_takes --on-behalf-of --on-behalf-of-email --dry-run"
  _cannot=()
  for _f in ${GIVEN[@]+"${GIVEN[@]}"}; do
    [[ " $_takes " == *" $_f "* ]] || _cannot+=("$_f")
  done
  if (( ${#_cannot[@]} > 0 )); then
    echo "$MODE_FLAG does not take ${_cannot[*]}: its request carries only $_carries. Nothing was sent." >&2
    [[ " ${_cannot[*]} " == *" --wait "* ]] \
      && echo "To follow it, read the status URL it prints (the --wait loop reads a podcast's)." >&2
    exit 1
  fi
fi
# ---- A writeup's own flags ask for a writeup ----------------------------------------------------
# Without --writeup they were dropped and a paid podcast was made instead.
if [[ -z "$_takes" && " ${GIVEN[*]-} " == *" --writeup-"* ]]; then
  echo "--writeup-format and --writeup-instructions need --writeup: without it the run makes another thing. Nothing was sent." >&2
  exit 1
fi

# ---- --through-intake: what the person left alone is not sent, and a real run leaves its record --------------------
# The Canvas sends a quality or a language only when the person picked one, so --tier and --language are sent only when
# given; untouched, the piece runs at the api's default (medium) and is priced and gated there. The piece's length is
# the brief's, not a field: --duration is the longest the run prices and will Create, a free account's 0.5 by default.
INTAKE_TIER=""
INTAKE_LANGUAGE=""
# A writeup with no language picked follows its topic, so --language is sent only when given there too.
WRITEUP_LANGUAGE=""
[[ "$MODE" == "writeup" && " ${GIVEN[*]-} " == *" --language "* ]] && WRITEUP_LANGUAGE="$LANGUAGE"
if [[ "$MODE" == "intake" ]]; then
  [[ " ${GIVEN[*]} " == *" --duration "* ]] || DURATION="0.5"
  [[ " ${GIVEN[*]} " == *" --tier "* ]] && INTAKE_TIER="$TIER"
  [[ " ${GIVEN[*]} " == *" --language "* ]] && INTAKE_LANGUAGE="$LANGUAGE"
  if [[ "$DRY_RUN" != "true" && -z "$INTAKE_RECORD" ]]; then
    echo "--through-intake needs --intake-record <file.json>: the run writes the questions asked, the brief card, the" >&2
    echo "answers sent and the waits there, for the critics to judge. Nothing was sent." >&2
    exit 1
  fi
elif [[ -n "$INTAKE_RECORD" ]]; then
  echo "--intake-record is the record of a --through-intake run, and this run has no intake. Nothing was sent." >&2
  exit 1
elif [[ -n "$NOTES_FILE" || -n "$FIRST_ANSWER" || "$NO_MUSIC" == "true" ]]; then
  echo "--notes-file, --first-answer and --no-music are choices of the intake: add --through-intake. Nothing was sent." >&2
  exit 1
fi
# The class orchestrator creates each lesson as --course's creates each episode: SERVICE_API_KEY and X-On-Behalf-Of
# alone, so the same owner rule holds, for the same reason (expected from the code; not observed on a live class).
if [[ "$MODE" == "class" && "$ON_BEHALF_OF" != user_* ]]; then
  echo "--class needs --on-behalf-of <user_…>: each lesson is created on its owner's behalf, and the creation gate is" >&2
  echo "expected to refuse an owner with no Clerk email, which the key's own identity and test_… ids are (from the" >&2
  echo "code and the current gate config; not observed on a live class). Nothing was sent." >&2
  exit 1
fi

# ---- Motion clips: validate, and never let the $0 default opt the job OUT of visuals --------
[[ "$MOTION_CLIPS" =~ ^[0-3]$ ]] || { echo "--motion-clips must be 0-3 (the API's VisualOptions bound), got: $MOTION_CLIPS" >&2; exit 1; }
if [[ "$MOTION_CLIPS" != "0" && "$VISUALS" == "false" ]]; then
  # The default sends visuals_opt_out=true, which would cancel the clips the job just bought.
  # Send neither key instead; the api turns motion_clips>0 into wants_visuals itself.
  VISUALS="auto"
  echo "  note: --motion-clips implies --visuals-auto (the default would opt the job out of visuals)" >&2
fi

# ---- The ending: only a run that makes a video can close on one --------------------------
# Without --short, --visuals, --visuals-auto or --motion-clips the request opts out of visuals, and the visuals worker
# returns before it closes any video on the ending: a paid run that cannot show what it asked for.
if [[ -n "$END_CTA" && "$VISUALS" == "false" && "$SHORT" == "false" ]]; then
  echo "--end-cta needs a run that makes a video (--short, --visuals, --visuals-auto or --motion-clips): this one" >&2
  echo "opts out of visuals, so no video would close on the ending. Nothing was sent." >&2
  exit 1
fi

# ---- Paid stills: validate, and never let a typo fail toward SPEND -------------------------
# This used to test `paid_stills.lower() != "off"`, so every value that was not literally off —
# `false`, `0`, `no`, `none`, `of`, and the EMPTY string — sent real_images:true and bought stills
# (qa #175 round-2 code critic). Same house style as --motion-clips above: validate, exit 1.
_paid_stills_lc=$(printf '%s' "$PAID_STILLS" | tr '[:upper:]' '[:lower:]')
case "$_paid_stills_lc" in
  on|off) PAID_STILLS="$_paid_stills_lc" ;;
  *) echo "--paid-stills must be 'on' or 'off', got: '$PAID_STILLS'" >&2; exit 1 ;;
esac
# REJECTED, not honoured, without clips. Honoured, it would order paid stills that no other flag
# here asks for; silently dropped, it hid a flag that did nothing.
if [[ "$PAID_STILLS_GIVEN" == "true" && "$MOTION_CLIPS" == "0" ]]; then
  echo "--paid-stills only applies with --motion-clips 1-3 (it sizes the stills bought alongside the clips)." >&2
  exit 1
fi

# ---- The producer: a temporary tree of kitesforu-workers origin/main, under the workers interpreter ---
# Read when the job buys clips (and the stills that ride with them), to price them; for every --course and --class,
# whose episodes and lessons may buy paid stills; and before a --wait for a video, to read the producer's
# by-design no-video reasons. WORKERS_SRC=<tree>/src overrides it, and the tree's ../config/model_catalog.csv is the
# catalog. A podcast that buys nothing priced and waits for no video needs no tree, so the T3 default path reads no
# repo and runs no git.
WORKERS_SRC_FOR_PLAN=""
CATALOG_LABEL=""
# `ensure_workers_tree "<what it is for>"`: sets WORKERS_SRC_FOR_PLAN (and CATALOG_LABEL) once, or says why it
# cannot and returns 1. It never exits, so each caller decides what a missing producer means: pricing refuses,
# the wait warns and keeps the frontend's rule.
ensure_workers_tree() {
  local purpose="$1" _wsha _wdate
  [[ -n "$WORKERS_SRC_FOR_PLAN" ]] && return 0
  if [[ ! -x "$WORKERS_PY" ]] || ! "$WORKERS_PY" -c 'import sys' >/dev/null 2>&1; then
    echo "Cannot $purpose: the workers interpreter '$WORKERS_PY' is missing or" >&2
    echo "does not run. Pricing imports the workers selector, so it runs under the workers venv: create it" >&2
    echo "(kitesforu-workers/.venv) or set KFU_WORKERS_PYTHON." >&2
    return 1
  fi
  if [[ -n "${WORKERS_SRC:-}" ]]; then
    WORKERS_SRC_FOR_PLAN="$WORKERS_SRC"
    CATALOG_LABEL="WORKERS_SRC=$WORKERS_SRC (explicit)"
    return 0
  fi
  _wsha=$(git -C "$WORKERS_REPO" rev-parse --verify --quiet "origin/main^{commit}") \
    || { echo "Cannot $purpose: no origin/main in $WORKERS_REPO (set KFU_WORKERS_REPO or WORKERS_SRC)." >&2; return 1; }
  _wdate=$(git -C "$WORKERS_REPO" log -1 --format=%cs "$_wsha")
  WORKERS_TREE=$(mktemp -d "${TMPDIR:-/tmp}/kfu-verify-workers.XXXXXX")
  git -C "$WORKERS_REPO" archive "$_wsha" -- src/workers config/model_catalog.csv | tar -x -C "$WORKERS_TREE" \
    || { echo "Cannot $purpose: git archive of workers $_wsha failed." >&2; return 1; }
  WORKERS_SRC_FOR_PLAN="$WORKERS_TREE/src"
  CATALOG_LABEL="kitesforu-workers origin/main ${_wsha:0:12} ($_wdate) select_provider + config/model_catalog.csv"
}
PLAN_PY="python3"
if [[ "$MOTION_CLIPS" != "0" ]]; then
  ensure_workers_tree "price the clips this job buys" \
    || { echo "Refusing the purchase: it cannot be priced. Nothing was sent." >&2; exit 1; }
  PLAN_PY="$WORKERS_PY"
elif [[ "$MODE" == "course" || "$MODE" == "class" ]]; then
  ensure_workers_tree "price the paid stills each episode may buy" \
    || { echo "Refusing the $MODE: it cannot be priced. Nothing was sent." >&2; exit 1; }
  PLAN_PY="$WORKERS_PY"
elif [[ "$MODE" == "intake" ]]; then
  ensure_workers_tree "price the paid pictures the producer may grant the piece" \
    || { echo "Refusing the intake run: its piece cannot be priced. Nothing was sent." >&2; exit 1; }
  PLAN_PY="$WORKERS_PY"
fi

# ---- The request, and the estimate and ACK decision computed FROM IT --------------------------
# ONE call builds the body, serializes it, and computes the estimate and the ACK decision from
# those bytes (verification_job.py `plan`). The estimate used to be built ~100 lines from the body
# and shared nothing with it: round 2 began buying stills while the printed estimate stayed
# byte-identical (qa #175 round-2 cost D1/D2). A purchase it cannot price is a refusal (exit 1),
# not a guess.
if [[ "$MODE" == "course" ]]; then
  PLAN=$("$PLAN_PY" "$HERE/verification_job.py" course-plan \
    "--topic=$TOPIC" "--duration=$DURATION" "--tier=$TIER" "--style=$STYLE" "--language=$LANGUAGE" \
    "--workers-src=$WORKERS_SRC_FOR_PLAN" "--catalog-label=$CATALOG_LABEL") \
    || { echo "Refusing: the course request could not be built and priced (reason above). Nothing was sent." >&2; exit 1; }
elif [[ "$MODE" == "intake" ]]; then
  PLAN=$("$PLAN_PY" "$HERE/verification_intake.py" plan "--topic=$TOPIC" "--duration=$DURATION" \
    "--tier=$INTAKE_TIER" "--language=$INTAKE_LANGUAGE" "--notes-file=$NOTES_FILE" ${NO_MUSIC:+--no-music} "--first-answer=$FIRST_ANSWER" \
    "--workers-src=$WORKERS_SRC_FOR_PLAN" "--catalog-label=$CATALOG_LABEL") \
    || { echo "Refusing: the intake run could not be planned and priced (reason above). Nothing was sent." >&2; exit 1; }
elif [[ -n "$FLOW" ]]; then
  PLAN=$("$PLAN_PY" "$HERE/verification_flows.py" plan "--flow=$FLOW" \
    "--topic=$TOPIC" "--duration=$DURATION" "--style=$STYLE" "--language=$LANGUAGE" "--target-id=$TARGET_ID" \
    "--writeup-format=$WRITEUP_FORMAT" "--writeup-instructions=$WRITEUP_INSTRUCTIONS" \
    "--writeup-language=$WRITEUP_LANGUAGE" \
    "--workers-src=$WORKERS_SRC_FOR_PLAN" "--catalog-label=$CATALOG_LABEL") \
    || { echo "Refusing: the $MODE_FLAG request could not be built and priced (reason above). Nothing was sent." >&2; exit 1; }
else
  PLAN=$("$PLAN_PY" "$HERE/verification_job.py" plan \
    "--topic=$TOPIC" "--duration=$DURATION" "--tier=$TIER" "--style=$STYLE" "--visuals=$VISUALS" \
    "--format=$FORMAT" "--content-rating=$CONTENT_RATING" "--source-writeup=$SOURCE_WRITEUP" \
    "--language=$LANGUAGE" "--motion-clips=$MOTION_CLIPS" "--paid-stills=$PAID_STILLS" "--short=$SHORT" \
    "--end-cta=$END_CTA" "--say=$SAY" \
    "--workers-src=$WORKERS_SRC_FOR_PLAN" "--catalog-label=$CATALOG_LABEL") \
    || { echo "Refusing: the request could not be built and priced (reason above). Nothing was sent." >&2; exit 1; }
fi
plan_field() {
  printf '%s' "$PLAN" | python3 -c '
import json, sys
v = json.load(sys.stdin)[sys.argv[1]]
print(("true" if v else "false") if isinstance(v, bool) else ("\n".join(v) if isinstance(v, list) else v))' "$1"
}
PAYLOAD=$(plan_field payload)
EST=$(plan_field est)
EST_DETAIL=$(plan_field est_detail)
PLAN_WARNINGS=$(plan_field warnings)
NEEDS_ACK=$(plan_field needs_ack)
REASON=$(plan_field ack_reason)
[[ -n "$PLAN_WARNINGS" ]] && printf '  %s\n' "$PLAN_WARNINGS" >&2
# A flow's doors come from its plan, beside its body: where it is POSTed, the reply key naming what it made, the
# trigger that starts a draft's generation (and the phrase its reply carries when it did), and the read route.
TRIGGER_PATH=""
if [[ -n "$FLOW" ]]; then
  NOUN=$(plan_field noun)
  CREATE_PATH=$(plan_field create_path)
  ID_KEY=$(plan_field id_key)
  TRIGGER_PATH=$(plan_field trigger_path)
  STARTED=$(plan_field started)
  READ_PATH=$(plan_field read_path)
fi
print_est_detail() { [[ -n "$EST_DETAIL" ]] && while IFS= read -r _l; do echo "    $_l" >&2; done <<< "$EST_DETAIL"; return 0; }
# An intake run's doors and the steps after its first POST come from its plan too.
if [[ "$MODE" == "intake" ]]; then
  UNDERSTAND_PATH=$(plan_field understand_path)
  TRIAL_PATH=$(plan_field trial_path)
  INTAKE_STEPS=$(plan_field steps)
fi

# ---- Ladder gate: anything beyond T3 needs a fresh founder ack -------------------
# Keyed on what the BODY orders (tier, visuals, duration, clips, stills), and the price is on the
# screen of whoever is asked for the ACK.
if [[ "$NEEDS_ACK" == "true" && "$DRY_RUN" == "true" ]]; then
  echo "  dry-run: a real run would need the ACK ($REASON) est=$EST" >&2
elif [[ "$NEEDS_ACK" == "true" ]]; then
  fresh="false"
  if [[ -f "$ACK_FILE" ]]; then
    age=$(( $(date +%s) - $(stat -f %m "$ACK_FILE" 2>/dev/null || stat -c %Y "$ACK_FILE") ))
    [[ $age -lt 3600 ]] && fresh="true"
  fi
  if [[ "$fresh" != "true" ]]; then
    echo "T4 ESCALATION BLOCKED ($REASON)— this is a real-price run. est=$EST" >&2
    print_est_detail
    echo "Ask the founder to run: touch $ACK_FILE   (valid 60 min)" >&2
    echo "Ladder: .claude/rules/03-money.md — name WHICH premium-only behavior you are testing." >&2
    exit 3
  fi
fi

# ---- Auth --------------------------------------------------------------------------
if [[ "$DRY_RUN" != "true" && -z "${TEST_API_KEY:-}" ]]; then
  TEST_API_KEY=$(gcloud secrets versions access latest --secret=TEST_API_KEY --project=kitesforu-dev 2>/dev/null) \
    || { echo "TEST_API_KEY not in env and Secret Manager fetch failed" >&2; exit 1; }
fi

# Born-short routing is a QUERY PARAM (crud.py: `?short_video=true`, P0d). The api keeps
# the length sent, up to 10 minutes, and refuses a longer one with a 422.
POST_URL="$API_BASE/v1/podcasts"
[[ "$SHORT" == "true" ]] && POST_URL="${POST_URL}?short_video=true"
# What the POST creates, the reply key that names it, and the route its status is read on.
ID_KEYS=(job_id id)
STATUS_ROUTE="podcasts"
if [[ "$MODE" == "course" ]]; then
  POST_URL="$API_BASE/v1/courses"
  NOUN="course"
  ID_KEYS=(course_id)
  STATUS_ROUTE="courses"
elif [[ -n "$FLOW" ]]; then
  POST_URL="$API_BASE$CREATE_PATH"
  ID_KEYS=("$ID_KEY")
elif [[ "$MODE" == "intake" ]]; then
  POST_URL="$API_BASE$UNDERSTAND_PATH"
fi
# A route with the id the create's reply named in place of "{id}".
route_for() { printf '%s%s' "$API_BASE" "${1//"{id}"/$2}"; }

if [[ "$MODE" == "course" ]]; then
  echo "Creating verification course: $(plan_field course_episodes) episodes x ${DURATION}min, quality_tier=$TIER asked," \
       "episodes priced at $(plan_field episode_tiers), lang=$LANGUAGE est=$EST" >&2
elif [[ -n "$FLOW" ]]; then
  echo "Creating verification $NOUN: $(plan_field summary) est=$EST" >&2
elif [[ "$MODE" == "intake" ]]; then
  _picked="untouched"; [[ -n "$INTAKE_TIER" ]] && _picked="picked"
  echo "Creating a verification piece through the intake: at most ${DURATION}min," \
       "quality_tier=$(plan_field tier_priced) ($_picked) est=$EST" >&2
else
  echo "Creating verification job: tier=$TIER duration=${DURATION}min visuals=$VISUALS lang=$LANGUAGE est=$EST" >&2
fi
print_est_detail

if [[ -n "$ON_BEHALF_OF" ]]; then
  # `X-On-Behalf-Of` is a CLERK USER ID, never an email. The api validates it with
  # `_validate_clerk_user_id` (kitesforu-api/src/api/auth/clerk.py), which accepts only a
  # `user_*` or `test_*` prefix; anything else raises `Invalid X-On-Behalf-Of user ID format`
  # and the caller sees a bare `{"detail":"Invalid authentication credentials"}` — a 401 that
  # looks like a BAD KEY and sends you hunting the wrong thing (measured 2026-08-08: the same
  # TEST_API_KEY returned HTTP 200 on `GET /v1/podcasts` at that moment, and 401 with no key,
  # so the key was provably fine). The email belongs in the SEPARATE `X-On-Behalf-Of-Email`.
  # Fail FAST and say so, rather than emitting a request whose rejection is unreadable. Checked
  # BEFORE the OWNER line, which used to reassure about a value it then rejected (qa #175 round-2
  # design, claims D7).
  if [[ "$ON_BEHALF_OF" != user_* && "$ON_BEHALF_OF" != test_* ]]; then
    echo "--on-behalf-of expects a CLERK USER ID (user_… or test_…), not '$ON_BEHALF_OF'." >&2
    if [[ "$ON_BEHALF_OF" == *@* ]]; then
      echo "  That looks like an email. The api validates this header as a user ID and will" >&2
      echo "  reject it with a 401 that reads 'Invalid authentication credentials'." >&2
      echo "  Pass the Clerk user ID; use --on-behalf-of-email for the address." >&2
    fi
    exit 2
  fi
fi

# WHOSE LIBRARY DOES THIS LAND IN? Without --on-behalf-of the job is owned by the API key's
# own identity (test_user_e2e), which does NOT appear on the founder's signed-in home page.
# Measured 2026-08-25: a whole afternoon of "verification" jobs landed on test_user_e2e; the
# founder opened beta.kitesforu.com, saw none of them, and asked "where are ur test couple
# videos u created". Verifying on a surface the reviewer cannot open is not verification —
# and nothing said so, because the owner was never printed. Now it always is.
# ...on STDERR, like every other banner here, so that `--dry-run 2>/dev/null` emits the request BODY
# and nothing else and can be piped straight to jq (round-1 code critic NIT).
if [[ -z "$ON_BEHALF_OF" ]]; then
  echo "  ⚠️  OWNER: the API key's own identity (test_user_e2e)." >&2
  echo "      This $NOUN will NOT appear on the founder's signed-in home page." >&2
  echo "      For anything a human must SEE, pass:  --on-behalf-of <user_…>" >&2
else
  echo "  OWNER: $ON_BEHALF_OF — visible in that account's library." >&2
fi

# EVERY HEADER, IN ONE ARRAY. The dry run prints it, the POST sends it, and the /status reads send
# it minus Content-Type. The dry run used to print hand-typed copies of two of them, in a different
# order from curl's, so a header added to curl would not have appeared in the rehearsal (qa #175
# round-2 design D6, code D6). The bearer is redacted when printed.
HDR_ARGS=(-H "Authorization: Bearer ${TEST_API_KEY:-}")
if [[ -n "$ON_BEHALF_OF" ]]; then
  HDR_ARGS+=(-H "X-On-Behalf-Of: $ON_BEHALF_OF")
  [[ -n "$ON_BEHALF_OF_EMAIL" ]] && HDR_ARGS+=(-H "X-On-Behalf-Of-Email: $ON_BEHALF_OF_EMAIL")
fi
POST_HDR_ARGS=("${HDR_ARGS[@]}" -H "Content-Type: application/json")

# THE DRY RUN EXITS HERE, NOT EARLIER: after the OWNER print and after the --on-behalf-of
# validation, because those are the two things it most needs to rehearse. It used to exit before
# both: `--dry-run --on-behalf-of <an email> --motion-clips 2` exited 0 with a clean-looking
# request, while the identical vector on the sending path is rejected with exit 2 (qa #175 round-1
# code critic and design D1).
if [[ "$DRY_RUN" == "true" ]]; then
  {
    echo "DRY RUN — nothing sent."
    if [[ "$MODE" == "intake" ]]; then
      echo "GET $API_BASE$TRIAL_PATH   (the owner's trial, recorded; an exhausted one stops the run before any spend)"
    fi
    echo "POST $POST_URL"
    for _h in "${POST_HDR_ARGS[@]}"; do
      [[ "$_h" == "-H" ]] && continue
      if [[ "$_h" == Authorization:* ]]; then echo "  -H 'Authorization: Bearer <TEST_API_KEY redacted>'"; else echo "  -H '$_h'"; fi
    done
    [[ -z "$PAYLOAD" ]] && echo "  (no body)"
    if [[ -n "$TRIGGER_PATH" ]]; then
      echo "then POST $(route_for "$TRIGGER_PATH" "<$ID_KEY>")   (no body; the same headers minus Content-Type)"
    fi
    if [[ "$MODE" == "intake" ]]; then
      echo "  -H 'Accept: text/event-stream'   (the understanding answers with an event stream)"
      while IFS= read -r _l; do echo "${_l//"{api}"/$API_BASE}"; done <<< "$INTAKE_STEPS"
      echo "the intake record: ${INTAKE_RECORD:-(none given; a real run refuses without --intake-record)}"
    fi
  } >&2
  # The BODY alone goes to stdout, so `--dry-run 2>/dev/null | jq .` works. Every banner above is
  # on stderr for the same reason (round-1 code critic NIT). An export's POST has no body, so nothing.
  if [[ -n "$PAYLOAD" ]]; then echo "$PAYLOAD"; fi
  exit 0
fi

# THE INTAKE RUN, in place of the POST: verification_intake.py run sends the trial read, the understanding and Create,
# writes the record, and exits 0 (a job, named in the record), 10 (no job: it stopped before Create, or the api
# refused Create) or 18 (Create went out and no job came back: a job MAY exist). Any other code is a runner that stopped
# without saying, and is treated as 18. The key reaches it in its environment, never in its arguments.
INTAKE_PRODUCT=""
record_value() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print($1)" "$INTAKE_RECORD" 2>/dev/null; }
run_the_intake() {
  local _irc=0
  POST_STATE="sent"
  # In the background, under `wait`: a script told to stop stops the runner too (on_exit), before it presses Create.
  TEST_API_KEY="$TEST_API_KEY" python3 "$HERE/verification_intake.py" run "--api-base=$API_BASE" \
    "--plan=$PLAN" "--record=$INTAKE_RECORD" "--on-behalf-of=$ON_BEHALF_OF" \
    "--on-behalf-of-email=$ON_BEHALF_OF_EMAIL" >/dev/null & RUNNER_PID=$!
  wait "$RUNNER_PID" || _irc=$?
  RUNNER_PID=""
  echo "  the intake record: $INTAKE_RECORD" >&2
  case "$_irc" in
    0)  JOB_ID=$(record_value 'd["job_id"]') || JOB_ID=""
        INTAKE_PRODUCT=$(record_value 'd["card"]["product"]') || INTAKE_PRODUCT=""
        if [[ -z "$JOB_ID" ]]; then
          echo "The intake run said it created a job and named none: a job MAY exist. Read the record and the owner's" >&2
          echo "library before re-running." >&2
          finish 8
        fi ;;
    10) POST_STATE="rejected"
        echo "No job was created (the reason, and whether the intake's own model calls were spent, is above)." >&2
        finish 1 ;;
    *)  echo "The intake run ended with code $_irc after it may have pressed Create: a $NOUN MAY exist. Read the record" >&2
        echo "and the owner's library before re-running." >&2
        finish 8 ;;
  esac
}

# THE POST. It is bounded (the /status reads always were, this was not, so a stalled api held the script
# with no word: #175 round-5 latency L3), and every outcome is classified by what it says about the job.
# A transport failure or a timeout can follow the api's write, so it is "a job MAY exist" (exit 8), never
# a plain failure a caller would retry.
if [[ "$MODE" == "intake" ]]; then
  run_the_intake   # above: returns with JOB_ID set, or finishes 1 (no job) or 8 (a job MAY exist)
else
  POST_STATE="sent"
  DATA_ARGS=()
  [[ -n "$PAYLOAD" ]] && DATA_ARGS=(-d "$PAYLOAD")
  POST_OUT=$(curl -sS --connect-timeout 15 --max-time 120 -X POST "$POST_URL" "${POST_HDR_ARGS[@]}" \
    ${DATA_ARGS[@]+"${DATA_ARGS[@]}"} -w $'\n%{http_code}') || {
    _rc=$?
    _how="curl exit $_rc"; (( _rc == 28 )) && _how="timed out, curl exit 28"
    echo "POST failed at the transport level ($_how). The $NOUN MAY have been created and charged:" >&2
    echo "check the owner's library before re-running, or this buys it twice." >&2
    finish 8
  }
  HTTP_CODE="${POST_OUT##*$'\n'}"
  RESP="${POST_OUT%$'\n'*}"
  JOB_ID=$(echo "$RESP" | python3 -c "import json,sys; d=json.load(sys.stdin); print(next((d[k] for k in sys.argv[1:] if d.get(k)), ''))" \
    "${ID_KEYS[@]}" 2>/dev/null || true)
  if [[ -z "$JOB_ID" ]]; then
    if [[ "$HTTP_CODE" =~ ^4[0-9][0-9]$ ]]; then
      # 4xx is decided before the job is written or any credit is charged: auth and validation before the
      # handler runs, then the free-trial and quota checks (402 TrialExhausted, 429 QuotaExceeded), all ahead of
      # the charge and the job doc (kitesforu-api routes/podcasts/crud.py create_podcast_job;
      # services/podcast_services.py create_job deducts and only then writes). A paid owner SHORT ON CREDITS is
      # not a 4xx: `check_user_quotas` raises InsufficientCreditsError, a bare Exception that create_podcast_job
      # maps to HTTP 500, so it lands in exit 8 below, "a job MAY exist" (#175 round-6 claims 2). The one 4xx
      # that can follow a create, the Idempotency-Key 409, needs a header this script does not send.
      # The course door's 4xx are of the same kind: auth (401), the creation gate (403) and request validation (422)
      # all run before create_course_endpoint, which answers every error of its own with a 500 (routes/courses/crud.py).
      # So are the class and writeup doors' (auth, validation and the rate limit before the handler, which answers its
      # own errors with a 500: routes/classes/crud.py, routes/writeups/crud.py), the video export's 404 and 409, raised
      # before its dispatch transaction writes anything (services/exports/continuous_video.py), and the SCORM export's
      # 400, 402, 403 and 404, all raised before its charge and its package record (routes/scorm/packages.py).
      POST_STATE="rejected"
      echo "The api REJECTED the request (HTTP $HTTP_CODE) before creating a $NOUN; nothing was charged. Response:" >&2
      echo "$RESP" >&2
      finish 1
    fi
    echo "No $NOUN id in the api's reply (HTTP ${HTTP_CODE:-none}). The $NOUN MAY have been created and charged: a 5xx or a" >&2
    echo "gateway timeout can follow the api's write. Check the owner's library before re-running. Response:" >&2
    echo "$RESP" >&2
    finish 8
  fi
fi
POST_STATE="created"
STATUS_URL="$API_BASE/v1/$STATUS_ROUTE/$JOB_ID/status"
[[ -n "$FLOW" ]] && STATUS_URL=$(route_for "$READ_PATH" "$JOB_ID")
echo "${ID_KEYS[0]}=$JOB_ID  (est $EST)"
echo "status: $STATUS_URL"
# An export already ready for this exact set of lessons answers 200 with its read body: nothing new was queued.
if [[ "$FLOW" == "video-export" && "$HTTP_CODE" == "200" ]]; then
  echo "  already ready for this exact set of lessons: nothing was queued, and the stored export is the one to grade" >&2
fi
# A course is created whether or not its curriculum generation starts: create_course_endpoint kicks it fail-open and
# says which in the reply's message ("Course created — curriculum generation started." or "... Generate curriculum to
# proceed.", kitesforu-api routes/courses/crud.py). A draft that never starts runs nothing, so it is exit 5.
if [[ "$MODE" == "course" ]]; then
  _kick=$(printf '%s' "$RESP" | python3 -c '
import json, sys
message = str(json.load(sys.stdin).get("message") or "")
print("started" if "curriculum generation started" in message.lower() else (message or "(no message)"))' 2>/dev/null) \
    || _kick="(the reply could not be read)"
  if [[ "$_kick" != "started" ]]; then
    echo "The course was created, but its curriculum generation did not start, so nothing will run. The api said: $_kick" >&2
    finish 5
  fi
fi

# ---- A class or writeup: the trigger that starts the draft's generation ----------------------------------------
# The create made a $0 draft, and this POST is what runs it. A writeup's trigger charges its credits; a class's
# charges none (start_curriculum_generation deducts nothing; the class's charge is POST /v1/classes/<id>/generate, which
# autopilot never calls). Its outcome is classified as the create's is: a 4xx refused it before anything ran or was
# charged (the creation gate's 403, a state 400, the rate limit's 429), so the draft exists and nothing will run:
# exit 5. A transport failure, a 5xx, or a reply that does not say generation started leaves it unknown whether it
# started: exit 8, which never invites a re-run.
if [[ -n "$TRIGGER_PATH" ]]; then
  TRIGGER_URL=$(route_for "$TRIGGER_PATH" "$JOB_ID")
  TRIGGER_OUT=$(curl -sS --connect-timeout 15 --max-time 120 -X POST "$TRIGGER_URL" "${HDR_ARGS[@]}" \
    -w $'\n%{http_code}') || {
    _rc=$?
    _how="curl exit $_rc"; (( _rc == 28 )) && _how="timed out, curl exit 28"
    echo "The $NOUN WAS created, but its generation trigger failed at the transport level ($_how): its generation MAY" >&2
    echo "have started. Read $STATUS_URL before re-running." >&2
    finish 8
  }
  TRIGGER_CODE="${TRIGGER_OUT##*$'\n'}"
  TRIGGER_RESP="${TRIGGER_OUT%$'\n'*}"
  _started=$(printf '%s' "$TRIGGER_RESP" | python3 -c '
import json, sys
message = str(json.load(sys.stdin).get("message") or "")
print("yes" if sys.argv[1] in message.lower() else "no")' "$STARTED" 2>/dev/null) || _started="no"
  if [[ "$TRIGGER_CODE" =~ ^2[0-9][0-9]$ && "$_started" == "yes" ]]; then
    echo "  the $NOUN's generation started (POST $TRIGGER_URL, HTTP $TRIGGER_CODE)" >&2
  elif [[ "$TRIGGER_CODE" =~ ^4[0-9][0-9]$ ]]; then
    echo "The $NOUN WAS created as a \$0 draft, but the api REFUSED its generation trigger (HTTP $TRIGGER_CODE): nothing" >&2
    echo "will run, and nothing was charged. Response:" >&2
    echo "$TRIGGER_RESP" >&2
    finish 5
  else
    echo "The $NOUN WAS created, but its generation trigger answered HTTP ${TRIGGER_CODE:-none} without saying it started:" >&2
    echo "its generation MAY have started. Read $STATUS_URL before re-running. Response:" >&2
    echo "$TRIGGER_RESP" >&2
    finish 8
  fi
fi

# ---- A class, writeup or export: read back what the api STORED --------------------------------------------------
# The same three reads as a T4's, on the flow's own read route (the status URL printed above), compared with the body
# sent by verification_flows.py check-stored: 6 = it stored other than was sent, 7 = it could not be read. In both the
# class, writeup or export WAS created.
if [[ -n "$FLOW" ]]; then
  _readback="unread"
  DIFFERS=""
  for _attempt in 1 2 3; do
    _snap=$(curl -sS --connect-timeout 10 --max-time 20 "$STATUS_URL" "${HDR_ARGS[@]}" 2>/dev/null) || _snap=""
    if DIFFERS=$(printf '%s' "$_snap" | python3 "$HERE/verification_flows.py" check-stored "--flow=$FLOW" \
                   "--requested=$PAYLOAD" "--created-id=$JOB_ID" "--target-id=$TARGET_ID" --snapshot - 2>/dev/null); then
      _readback="read"
      break
    fi
    sleep 2
  done
  if [[ "$_readback" != "read" ]]; then
    echo "UNVERIFIED: $NOUN $JOB_ID WAS created, but what the api stored could not be read back (3 attempts)." >&2
    echo "Read $STATUS_URL before grading it, and before re-running anything." >&2
    finish 7
  fi
  if [[ -n "$DIFFERS" ]]; then
    echo "THE API STORED OTHER THAN THIS SCRIPT SENT. The $NOUN $JOB_ID WAS created as stored:" >&2
    while IFS= read -r _l; do echo "  $_l" >&2; done <<< "$DIFFERS"
    echo "The estimate above does not describe it. Read $STATUS_URL before re-running." >&2
    finish 6
  fi
  echo "  read back: the api stored the $NOUN as sent" >&2
fi

# ---- Read back what the api STORED, for every run the ACK gate priced -------------------------
# The api clamps a FREE subscription silently. `podcast_services.create_job` drops visual_options
# (`visual_options_resolved = None` when not tier_is_paid) and lowers any quality above `medium`,
# and the 200 response says nothing. So a T4 could be created, charged and approved for clips it
# will never render. `GET /status` echoes the stored request (`inputs`, `quality_tier`).
# 6 = stored less than asked; 7 = could not read it. In both the job WAS created.
# A course has nothing here to read back: /v1/podcasts/<id>/status does not serve a course, and the estimate above
# prices every tier its episodes can run at. A class, writeup or export was read back on its own route above.
if [[ "$NEEDS_ACK" == "true" && "$MODE" == "podcast" ]]; then
  _readback="unread"
  SHORTFALL=""
  for _attempt in 1 2 3; do
    _snap=$(curl -sS --connect-timeout 10 --max-time 20 "$API_BASE/v1/podcasts/$JOB_ID/status" "${HDR_ARGS[@]}" 2>/dev/null) || _snap=""
    if SHORTFALL=$(printf '%s' "$_snap" | python3 "$HERE/verification_job.py" check-stored --requested "$PAYLOAD" --snapshot - 2>/dev/null); then
      _readback="read"
      break
    fi
    sleep 2
  done
  if [[ "$_readback" != "read" ]]; then
    echo "UNVERIFIED: job $JOB_ID WAS created, but what the api stored could not be read back (3 attempts)." >&2
    echo "Read its visual_options and quality_tier before grading it, and before re-running anything." >&2
    finish 7
  fi
  if [[ -n "$SHORTFALL" ]]; then
    echo "THE API STORED LESS THAN THIS SCRIPT ASKED FOR. Job $JOB_ID WAS created and charged for what it stored:" >&2
    while IFS= read -r _l; do echo "  $_l" >&2; done <<< "$SHORTFALL"
    echo "The usual cause is the owner's subscription: a free tier drops visual_options and caps quality at" >&2
    echo "medium (kitesforu-api podcast_services.create_job). The estimate above does not describe this job." >&2
    echo "Do not re-run with the same owner; it gets the same clamp." >&2
    finish 6
  fi
  echo "  read back: the api stored the requested quality_tier and visual_options" >&2
fi

if [[ "$WAIT" == "true" ]]; then
  # BOUNDED, AND A PROBE FAILURE IS ITS OWN STATE.
  #
  # The bound exists because a poll loop billed Cloud Run for 8 days 17 hours. A bound alone does
  # not fix the class: the loop used to fold an UNREADABLE status into "keep waiting", 60 useless
  # requests (in the unbounded ancestor, ~26,000). A probe that cannot answer is a DIFFERENT
  # condition from "still running", and three in a row abort with exit 9 (the job exists).
  #
  # A TRANSPORT failure is a failed probe too. `RAW=$(curl ...)` under `set -e` used to END the
  # script on one timeout (curl exit 28) or refused connection (7), with no message, skipping the
  # probe counter entirely. On a paid wait that abandons a render being charged for, and invites a
  # re-run that buys it twice (qa #175 round-3 code FIX-1, design FIX-1, cost FIX-2).
  #
  # WHAT TO WAIT FOR: ONE readiness rule, the package's (kitesforu_qa.visual_readiness, #175 round 5).
  # `status` turns terminal when the AUDIO completes; visuals run on a parallel subscriber and finish
  # later. A run that asked for a video (the script's own --visuals / --visuals-auto / purchase, OR the
  # doc's wants_visuals) is gradeable only when the module says the read is `trustworthy` (the ladder is
  # `ready` and the clips_settled_at stamp is not cleared) AND the same clip fingerprint holds for the
  # settled_clips window across reads. Only that read's hero count is reported. A read the module calls
  # `terminal` ends the wait with exit 5, naming the reason, once two reads a poll apart agree (workers say a
  # retry can flip failed_assembly back to ready): video_status=failed_assembly, visual.status=failed, or one of
  # the PRODUCER'S by-design reasons (audio_only_no_clips and three more, read once below from
  # workers video_skip_reasons) with no video and no live lease. Any other reason beside a rendering or
  # assembling ladder is a retry, and the wait keeps going (#175 round 6: round 5 exited 5 on
  # `rendering` + `assembly_failed` about two minutes after the audio, during a retry).
  # The shell branches on the module's verdicts (`terminal`, `trustworthy`) and does not re-derive them.
  #
  # HOW LONG, by wall clock (SECONDS), and never STARTING a poll whose sleep plus its probe's own
  # timeout would end past the budget, so the printed bound is the real ceiling (#175 round-5 latency
  # N2). The budgets are chosen, and the census beside each says how often a healthy job outlasts it.
  # Read-only census 2026-10-10, newest 600 podcast_jobs by created_at, video time = the GCS object
  # time_created of the compartment's video (the job doc stamps no video time). Command:
  #   scripts/verification_job_census.py --population <ids file> --section timing
  # (the ids are frozen in a file kept OUT of this public repo; --refresh-population writes a new one).
  #   audio-only, 1800s: created -> completed_at p99 1208s, max 2761s (n=591, the 2026-10-08 census)
  #   a video, no purchase, 5400s: created -> video, 18 of 443 jobs after 5400s (p95 3597s)
  #   purchased clips, 10800s: created -> video, 3 of 21 jobs after 10800s (median 4280s, p90 12719s)
  # THE PURCHASED BUDGET IS NOT MEASURED ON WHAT THIS SCRIPT BUYS (#175 round-6 latency L6-2). All 21 jobs
  # behind it are ultra / motion_clips 3 / one owner; no low-tier 1-2 clip purchase has ever been timed, so
  # 10800s is a guess for that shape, in either direction.
  #   FIRST PAID ROUND, created -> video: not yet run. Record its job id and time here when it is.
  # Running out is exit 4, never success: a paid --wait can run out while the job is healthy.
  # Once the audio is done, poll once a minute: a video is minutes away, and the clip array needs reads
  # a window apart. (The 60 s cadence used to be justified by a refund transaction each /status read ran;
  # api #867 moved that refund to the watchdog sweep, so the reason is latency, not cost.)
  TERMINAL_STATUSES=$(python3 "$HERE/../src/kitesforu_qa/job_status.py" terminal)
  FINISHED_STATUSES=$(python3 "$HERE/../src/kitesforu_qa/job_status.py" finished-rendering)
  SETTLE_WINDOW_S=$(python3 "$HERE/verification_job.py" settle-window)
  in_list() { [[ -n "$1" && " $2 " == *" $1 "* ]]; }
  AUDIO_BUDGET_S=1800
  VISUALS_BUDGET_S=5400
  PURCHASE_BUDGET_S=10800
  POLL_INTERVAL_S=15
  VISUALS_POLL_INTERVAL_S=60
  PROBE_TIMEOUT_S=20
  MAX_CONSECUTIVE_PROBE_FAILURES=3
  EXPECT_VIDEO="no"
  [[ "$VISUALS" != "false" || "$MOTION_CLIPS" != "0" ]] && EXPECT_VIDEO="yes"
  # A short's piece IS its video, and the job doc of a short carries no wants_visuals, so an intake run whose brief made
  # a short waits for the video; an episode waits as any run that sent no visuals key does.
  [[ "$INTAKE_PRODUCT" == "short" ]] && EXPECT_VIDEO="yes"
  # THE PRODUCER'S BY-DESIGN NO-VIDEO REASONS, read once, imported and never copied (#175 round 6). Without
  # them no skip reason ends the wait: the frontend's rule, which waits (to the budget, exit 4) rather than
  # call a retry terminal.
  NO_VIDEO_REASONS=""
  if [[ "$EXPECT_VIDEO" == "yes" ]]; then
    if ensure_workers_tree "read the producer's no-video reasons" \
       && NO_VIDEO_REASONS=$("$WORKERS_PY" "$HERE/verification_job.py" no-video-reasons \
                               "--workers-src=$WORKERS_SRC_FOR_PLAN"); then
      echo "  a video ends the wait early only on the producer's by-design reasons: $NO_VIDEO_REASONS" >&2
    else
      NO_VIDEO_REASONS=""
      echo "  ⚠️  the producer's no-video reasons could not be read (above). No skip reason will end this wait;" >&2
      echo "      a job that will never make its video waits out the budget and exits 4." >&2
    fi
  fi
  probe_failures=0
  polls=0
  scheduled=0
  LAST_STATUS=""; VIDEO_EXPECTED="$EXPECT_VIDEO"; PHASE=""; REASON=""; SETTLE=""; HERO="0"
  FP=""; FP_STILL_S=0; PREV_ENDING=""
  AUDIO_DONE_AT=""
  RESULT=""
  wait_start=$SECONDS
  [[ "$MODE" == "intake" ]] && INTAKE_WAIT_BEGAN="yes"
  echo "Polling until gradeable (wall clock, at most: audio-only ${AUDIO_BUDGET_S}s; a video ${VISUALS_BUDGET_S}s; purchased clips ${PURCHASE_BUDGET_S}s)..."
  while :; do
    _budget=$AUDIO_BUDGET_S
    [[ "$VIDEO_EXPECTED" == "yes" ]] && _budget=$VISUALS_BUDGET_S
    (( MOTION_CLIPS > 0 )) && _budget=$PURCHASE_BUDGET_S
    _interval=$POLL_INTERVAL_S
    [[ -n "$AUDIO_DONE_AT" ]] && _interval=$VISUALS_POLL_INTERVAL_S
    # Never START a poll that could end past the budget: its sleep and its probe's own timeout must fit.
    # The scheduled sleep total bounds it too, so the bound holds even where time does not advance.
    (( SECONDS - wait_start + _interval + PROBE_TIMEOUT_S > _budget || scheduled + _interval > _budget )) && break
    polls=$(( polls + 1 ))
    # In the background, under `wait`: a trapped signal is acted on at once, not after the sleep (on_exit).
    sleep "$_interval" & SLEEP_PID=$!
    wait "$SLEEP_PID"
    SLEEP_PID=""
    scheduled=$(( scheduled + _interval ))
    RAW=$(curl -sS --connect-timeout 10 --max-time "$PROBE_TIMEOUT_S" "$API_BASE/v1/podcasts/$JOB_ID/status" "${HDR_ARGS[@]}" 2>/dev/null) || RAW=""
    IFS='|' read -r STATUS _vexp _phase _reason _settle _fp _hero _terminal _trustworthy <<< "$(printf '%s' "$RAW" \
      | python3 "$HERE/verification_job.py" status-fields --snapshot - --expect-video "$EXPECT_VIDEO" \
          --no-video-reasons "$NO_VIDEO_REASONS")"
    if [[ -z "$STATUS" ]]; then
      probe_failures=$((probe_failures + 1))
      _why="${RAW:0:120}"; [[ -z "$RAW" ]] && _why="(no response: transport failure or timeout)"
      echo "  [$polls] (status unreadable — probe failure $probe_failures/$MAX_CONSECUTIVE_PROBE_FAILURES): $_why"
      if (( probe_failures >= MAX_CONSECUTIVE_PROBE_FAILURES )); then
        RESULT="unreadable"; break
      fi
      continue
    fi
    probe_failures=0
    LAST_STATUS="$STATUS"; VIDEO_EXPECTED="$_vexp"; PHASE="$_phase"; REASON="$_reason"; SETTLE="$_settle"
    _vis=""
    [[ "$VIDEO_EXPECTED" == "yes" ]] && _vis="  video=$PHASE ($REASON) clips_settled_at=$SETTLE"
    echo "  [$polls] $STATUS (waited $(( SECONDS - wait_start ))s)$_vis"
    if in_list "$STATUS" "$TERMINAL_STATUSES" && ! in_list "$STATUS" "$FINISHED_STATUSES"; then
      RESULT="ended"; break
    fi
    in_list "$STATUS" "$FINISHED_STATUSES" || continue
    [[ -z "$AUDIO_DONE_AT" ]] && AUDIO_DONE_AT=$(( SECONDS - wait_start ))
    if [[ "$VIDEO_EXPECTED" != "yes" ]]; then RESULT="gradeable"; break; fi
    # The module's two verdicts, as status-fields emits them; nothing here re-derives them from the phase.
    if [[ "$_terminal" == "yes" ]]; then
      FP=""; FP_STILL_S=0
      if [[ "$PREV_ENDING" == "$PHASE:$REASON" ]]; then RESULT="no_video"; break; fi
      PREV_ENDING="$PHASE:$REASON"
    elif [[ "$_trustworthy" == "yes" ]]; then
      PREV_ENDING=""
      if [[ "$_fp" != "$FP" ]]; then
        FP="$_fp"; FP_STILL_S=0          # the array moved: start the window again
      else
        FP_STILL_S=$(( FP_STILL_S + _interval ))
        if (( FP_STILL_S >= SETTLE_WINDOW_S )); then HERO="$_hero"; RESULT="gradeable"; break; fi
      fi
    else
      PREV_ENDING=""; FP=""; FP_STILL_S=0  # not ready, or a pass is writing the array: no read of it counts
    fi
  done
  _waited=$(( SECONDS - wait_start ))
  case "$RESULT" in
    unreadable)
      echo "ABORTING: cannot read job status ($probe_failures consecutive failures, waited ${_waited}s)." >&2
      echo "This is a PROBE failure, not a job state — check auth (TEST_API_KEY), the api and the network." >&2
      echo "Job $JOB_ID WAS created and may still be running; read it directly rather than polling blind, and do not re-run it." >&2
      finish 9 ;;
    ended)
      # failed / cancelled: terminal, and there is no episode. It used to exit 0 with "grade it".
      echo "ENDED: job $JOB_ID is '$LAST_STATUS' after waiting ${_waited}s. There is nothing to grade." >&2
      finish 5 ;;
    no_video)
      echo "ENDED: job $JOB_ID finished its audio ('$LAST_STATUS') but NO VIDEO is coming: $PHASE, $REASON" >&2
      echo "(the same on two reads a poll apart, waited ${_waited}s). A run that asked for a video has nothing to grade for it." >&2
      finish 5 ;;
    gradeable)
      if [[ "$VIDEO_EXPECTED" == "yes" ]]; then
        echo "Video ready and its clip array settled (unchanged for ${FP_STILL_S}s, clips_settled_at $SETTLE): $HERO delivered hero clip(s)."
        if (( MOTION_CLIPS > 0 && HERO < MOTION_CLIPS )); then
          echo "⚠️  Only $HERO of $MOTION_CLIPS PURCHASED clip(s) landed in the delivered video. That is a finding to" >&2
          echo "   grade, not a pass: the rest failed or were refunded (read visual_veo on the job doc)." >&2
        fi
      fi
      case "$LAST_STATUS" in
        needs_review) _what="finished, held for human review (audio usable)" ;;
        failed_qa)    _what="finished, failed the automatic QA gate (audio may still be usable)" ;;
        *)            _what="finished" ;;
      esac
      echo "Final status: $LAST_STATUS — $_what, after waiting ${_waited}s. Grade it with the \$0 battery: kqa / Artifact.load('$JOB_ID')"
      exit 0 ;;
  esac
  if [[ -z "$LAST_STATUS" ]]; then
    echo "Final status: UNKNOWN (never read a status in ${_waited}s of waiting, $polls polls) — job $JOB_ID WAS created; read it directly." >&2
    finish 9
  fi
  # RUNNING OUT IS NOT SUCCESS. The loop used to fall through and exit 0 with whatever non-terminal
  # status it last read, so the caller could not tell a finished job from one still rendering.
  if [[ -n "$AUDIO_DONE_AT" ]]; then
    echo "TIMED OUT after waiting ${_waited}s ($polls polls): job $JOB_ID finished its audio ('$LAST_STATUS', waited +${AUDIO_DONE_AT}s)," >&2
    echo "but its video is not ready to grade: ${PHASE:-none} (${REASON:-no read}), clips_settled_at ${SETTLE:-none}." >&2
    if [[ "$PHASE" == "ready" ]]; then
      echo "The video exists but its clip array never held still for ${SETTLE_WINDOW_S}s, so no clip count was taken." >&2
    fi
    echo "This is NOT a result: a healthy paid job can outlast this wait (see the budgets in this script). Re-read it later: kqa / Artifact.load('$JOB_ID')" >&2
  else
    echo "TIMED OUT after waiting ${_waited}s ($polls polls): job $JOB_ID last read as '$LAST_STATUS'." >&2
    echo "This is NOT a result — the job is still running and nothing here is gradeable yet." >&2
    echo "Re-read it later: kqa / Artifact.load('$JOB_ID')" >&2
  fi
  finish 4
fi
