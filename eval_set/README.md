# The prompt eval set

26 fixed rows (`rows.yaml`) that every prompt or writer-model change is judged on, blind, before it rolls out
(prompt-architecture plan, section 3). The harness is `src/kitesforu_qa/prompt_eval/`. Only its `judge` command
spends: one model call per unanswered openai or google packet. Everything else costs $0 and calls no model.

**This repo is public. It holds the rows and the code only.** A row's frozen research, plan and every arm's
outputs are real content: they live in a private fixtures directory, by default `~/kfu-work/evals/prompt-eval-set/`.
Every command takes `--fixtures DIR` and refuses a directory inside this checkout, and
`tests/test_the_repo_holds_no_eval_fixture.py` fails if a fixture-shaped file is committed. Never put fixtures in
`kitesforu-dev-podcasts` either: that bucket is public.

## The fixtures directory

```
rows/<row_id>/research.md          frozen research snapshot (absent when the job ran no research)
rows/<row_id>/plan.md              frozen plan snapshot (absent when the job had none)
rows/<row_id>/source.json          which job the row was frozen from (the public rows.yaml keeps source_job empty)
rows/<row_id>/brief.json           the confirmed brief: {"audience", "must_include": [...], "end_cta": [...]} (absent
                                   when the job had none)
arms/<arm>/arm.json                optional {"model": "<catalog id>", "prompt": "<what the prompt is>"}
arms/<arm>/<row_id>/<sample>.json  one output: {"dialogue": [{"speaker": "Host1", "text": "..."}]} or {"text": "..."}
hand_labels/restatement/<arm>/<row_id>/<sample>.json
                                   an output's hand label: {"turns": [{"turn", "starts", "label", "earlier", "why"}]}
judging/<run>/                     packets/, manifest.json, key.json, answers/, report.json, report.txt
```

## Freeze a row's inputs from an existing job (read-only; not automated yet)

Pick a completed job whose request matches the row (topic, door and preferences). Read its `podcast_jobs`
document; never write to it. On a short explainer job of 2026-11-25 the fields were:

- the request as stored: `inputs` (topic, duration_min, style, language);
- the research: `research_results[*].content` (joined in order) -> `rows/<row_id>/research.md`;
- the plan: `preferences._nonfiction_blueprint` and `outline` for non-fiction; a fiction job's `story_plan` /
  `story_brief` were empty on that witness, so confirm the fiction fields on a real fiction job before freezing one;
- the shipped script, if the baseline reuses it: `outputs.script.dialogue` -> `arms/shipped/<row_id>/1.json`.

```python
from google.cloud import firestore
doc = firestore.Client(project="kitesforu-dev").collection("podcast_jobs").document(JOB_ID).get().to_dict()
```

Write the job id to `rows/<row_id>/source.json` in the fixtures directory, never into `rows.yaml`. A course, class
or interview-prep row is frozen from the child episode job named by its `episode`. Any person or resume in a
frozen input must be synthetic; if the source job used real personal content, do not freeze it.

## Run an arm

An arm is one prompt with one writer model. Render each row's prompt from its frozen inputs, call the writer through
the workers' provider adapters by catalog id (plan section 4; that runner is not built yet), and write each sample
to `arms/<arm>/<row_id>/<sample>.json`. Two samples per row; the noise band needs them. Log the spend estimate to
the ledger before the run, and the actual after.

## Judge

```
python -m kitesforu_qa.prompt_eval packets --run 2026-12-01-baseline --arm shipped --arm brief-luna
```

writes one packet per judge pass to `judging/<run>/packets/`, a `manifest.json` saying which persona and model
family reads each packet, and `key.json` apart from them. Every routed judge in every family (anthropic, openai,
google) reads every row twice, the second time in the reverse order. A packet holds the request (`what`,
`who_it_is_for`, `ask`) and the outputs as `Script A`, `Script B`...; never an arm, model, prompt or sample name.
`packets` refuses a run whose outputs name an arm's model.

One judge per manifest line, from that family, given only its persona file (`hero_users/personas/*.yaml`, by
`name:`) and its packet: never the key, never the arm list, never what you expect. Typical users (`role: verdict`)
answer keep-listening, sounds-like-a-person, did-what-was-asked, defects and a ranking; experts (`role: defects`)
list defects only. Each answer is `judging/<run>/answers/<packet_id>.json`.

```
python -m kitesforu_qa.prompt_eval judge --run 2026-12-01-baseline --family openai --dry-run \
    --workers-repo ~/gitprojects/kitesforu/kitesforu-workers
python -m kitesforu_qa.prompt_eval judge --run 2026-12-01-baseline --family anthropic --emit-briefs DIR
```

For `openai` and `google`, `judge` sends each unanswered packet of that family to the model (`--model`, default
`gpt-5.4-mini` and `gemini-3.5-flash-lite`): the persona file as the system text, the packet file as the message,
nothing else. A reply is written only when `unblind` would accept it; a refused reply or a failed call is asked once
more, then the packet is counted unanswered. An answer already on disk is never asked again, so a run can be
repeated. It prints the calls, the tokens and the $, priced from the workers checkout's `origin/main` (input from
`config/model_catalog.csv`, output from `common/pricing.py`) or from `--price-in`/`--price-out`, and refuses a
model neither prices. `--dry-run` prints the calls and a ceiling (input from characters / 4, every output at the
16,000-token cap, and, when every reply is refused, each retry's input grown by the refused reply and its correction)
and sends nothing: log that ceiling to the ledger before the real run. A call that failed after the provider billed
it is counted in the $ line; a call that got no usage back (a timeout) is named as tokens unknown. OpenAI needs
`OPENAI_API_KEY`; Gemini goes through Vertex AI on your gcloud login. The `anthropic` family is not called here:
`--emit-briefs DIR` writes one self-contained brief per unanswered packet for an in-session agent, which writes its
answer to the path the brief names.

```
python -m kitesforu_qa.prompt_eval unblind --run 2026-12-01-baseline
```

prints, per row and arm, the mean rank (0 best, 1 worst, normalised per packet), the keep-listening rate and each
one's n; per row, the noise band (the largest spread between two samples of one arm); and per arm, the score
pooled over rows and split by judge family. A malformed answer is refused, not dropped; unanswered packets are
counted. Two samples per row is small n, and every report says the n.

## Restatement: two labellers and a hand label

A turn restates when its main point was already made earlier in the piece; the full definition is the docstring of
`src/kitesforu_qa/prompt_eval/restatement.py`, and every restatement packet carries it word for word.

```
python -m kitesforu_qa.prompt_eval packets --run 2026-12-08-restatement --role restatement \
    --family openai --family google --rows-file ROWS --row ROW --arm ARM
python -m kitesforu_qa.prompt_eval judge --run 2026-12-08-restatement --family openai --dry-run \
    --workers-repo ~/gitprojects/kitesforu/kitesforu-workers
python -m kitesforu_qa.prompt_eval unblind --run 2026-12-08-restatement
```

`--role restatement` gives every output its own packet per family: its turns numbered (a dialogue's lines; a text's
paragraphs, or a one-paragraph transcript's sentences), and nothing about who made it. An arm needs an output on at
least one of the rows, not on every row. Every such run also labels the two synthetic controls in
`restatement_controls.py` (one restates its thesis in about 40% of its words, one never does). The labeller is
given `restatement.LABELLER_ROLE`, not a persona file. The key holds each output's turn word counts and its hand
label from `hand_labels/restatement/` when the fixtures hold one; a hand label whose turns no longer open the
output's turns is refused. `unblind` prints each labeller's share of words in restating turns per row and arm (with
half-new turns added, and the close and the asks apart); whether its restated control scored above its all-new
control (its shares do not count otherwise); and, for every two labellers including `hand`, the per-turn agreement
and Cohen's kappa with n, pooled over the real outputs and per output (the controls are left out of agreement).

## Instruments ($0, measurements, never gates)

```
python -m kitesforu_qa.prompt_eval instruments --arm brief-luna --out ~/kfu-work/evals/prompt-eval-set/measures.json
```

- **Length against budget**: words against the floor and ceiling the workers hand the row's author
  (`compute_word_budget` at the fallback pace of 128 wpm, a born-short at 128 × 165/157 with a ±10% band, an episode
  ±15%, minus the non-speech the workers plan when no job config is known). A writeup is measured against its word
  target ±15%. `tests/test_prompt_eval_length_matches_the_workers.py` re-derives every row from the workers' own
  code and fails when the two disagree. A job that opts into an intro or a music bed carries more non-speech, so its
  real target is a few words lower.
- **Copied-template phrases**: counts of `copied_phrases.yaml`, seeded from the 2026-11-26 census.
- **Unsourced names**: capitalised names whose words the material (request plus frozen snapshots) never mentions.
  A simple capitalised-word diff, not NER: it also counts places and brands, misses a name that starts a sentence
  on its own, and is blind on scripts without letter case (Hindi).

Four more read the script for what a listener gets, English rows only (another language reports "not measured"):

- **Terms before meaning** (`terms_before_meaning.py`): acronyms, named methods and rare words (not in
  `everyday_words.txt`, the GPT-2 single-token words) heard before, or without, a plain meaning. Words in the row's
  audience line and the brief's audience are known; RSA and RSA-2048 count once. Reported per asked minute. A
  first screen: it flags plain words the list lacks and cannot see an everyday word used in a technical sense, so
  hand-check the flags before quoting a count.
- **Dangling references** (`dangling_references.py`): "job three" with no job one or two, an opening "Second," with
  no "First,", and a promised count the script then numbers short.
- **Asks** (`asks_delivered.py`, from `brief.json`): which must-include asks the script says (a ticked `end_cta`
  covers like / subscribe / share / comment), which subjects it names (a word-overlap proxy), and how many asks are
  about form, length or research and so are left to the judges.
- **Wrong sums** (`arithmetic_claims.py`): equations ("2049 = 7 x 11") and sums carried through a conclusion ("30
  + 10 years means start 20 years before"), in the script and, separately, in the frozen research.

`instruments` first runs every instrument's synthetic controls (`instrument_controls.py`) and measures nothing when
one does not hold. `--details` prints each output's flags (private content: never paste it into this repo).

## Changing the set

A row change is its own PR and bumps `version` in `rows.yaml`; a change to `copied_phrases.yaml` is its own PR too.
Scores from before and after either change are not comparable. Founder call 6.6 (approve the topic list) is open.
