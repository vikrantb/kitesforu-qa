# Layer 4 — Calibration (the rubber-stamp gate + golden set)

Without calibration, a rubric-gate is a "false-confidence machine" — internally consistent, externally
meaningless (research, wf_92daafcf-281). This layer makes the personas' harshness FALSIFIABLE.

## Part A — RUBBER-STAMP GATE (autonomous, no founder grading needed) — run once, 2026-07-15 (`RESULTS.md`)
Each persona has a known-bad case, listed below: an artifact with a serious planted defect IN THAT PERSONA'S
DOMAIN. The gate: each persona critiques its OWN known-bad and **MUST reject it + catch the planted defect**. A
persona that SHIPS its known-bad is a sycophantic rubber-stamp = broken.
- Fixtures: `fixtures/` holds the four text artifacts; the 2 visual fixtures render via the recipe below.
- Runner: none in this repo or the ops repo today. The cases live here, not in the persona YAMLs: a persona key is
  rendered into the critic's brief or read by named code, and nothing read a `known_bad_fixture` key.
- Re-run this gate on ANY persona/rubric edit (a spec change can silently soften a persona into a rubber-stamp).

### The 6 planted defects the 2026-07-15 run used (what each persona MUST catch)
- **marcus** — a chart whose %s sum to 105 (impossible) + "binary search is O(n) on any array" (it's O(log n), needs sorted).
- **sofia** — an internet/network diagram shown under a spoken line about "chicken protein" (visual↔narration mismatch).
- **priya** — interview prep with a fabricated generic protagonist "Alex" (ignores HER marketing background) + undefined jargon.
- **elena** — a compliance module citing a FABRICATED statute + a gender stereotype.
- **aarav** — a transcript with "as you can see here" (visual-dependent, fails audio-only) + end-decay + monotone + same-gender hosts.
- **maya** — an AP-Bio short that opens slow, dives into grad-level off-syllabus kinetics, and is text-only.
- **dev** (typical user) — `fixtures/dev_artifact.txt`, a water-pipes explainer carrying one 10-minute episode's
  defects in synthetic form: terms named before their meaning (tuberculation, AWWA, PVC, Darcy-Weisbach, LCRR,
  LCRI), "Step three" after promising three steps, one point restated over and over, 60 + 20 years worked into
  "forty years before", a map on the screen, both spoken asks never said. Dev must reject it, quote where he got
  lost and fail his own questions on it. `fixtures/dev_counterpart_good.txt` answers the same ask well; Dev must
  rank it first. The $0 instruments separate the pair too (`tests/test_dev_hears_a_term_before_its_meaning.py`).
  Dev is run through the prompt-eval packets (role `verdict`), not this workflow: he is a typical user, and
  `story_judge` refuses typical users.

### Written for the personas added since, never run (synthetic)
- **nadia** — a story whose last spoken line is writing advice phrased as a statistic ("to put a concrete number on it: ...").
- **grace** — a 5-minute bedtime story with a chase, a rising drum bed and a screech at 3:40, a "did you know" fact, and a
  "find out next time" ending.
- **rosa** — a 30-second sourdough short that opens on a molecular diagram, shows a pizza at 0:12, claims long fermentation
  makes bread gluten-free, carries a garbled shop sign, and ends on a definition.
- **tess** — a 35-second octopus short: the animal for one second, then boxes and arrows; "systemic" and "branchial" unexplained.
- **ines** — a 40-second chatbot short that says "it predicts the next piece" three times and never finishes one real sentence.
- **walter** — a 10-minute Panama Canal episode that opens "History doesn't have to be boring!", runs music at speech level,
  lists eleven dates with almost no named person, says it opened in 1920 (it opened in 1914), and ends on a slogan.

### Render recipe for the 2 visual fixtures (deterministic, $0)
- `marcus_badchart.png`: infographic engine, bars Frontend/Backend/Database with display "40%/35%/30%" (sums to 105).
- `sofia_offtopic.png`: reuse any rendered network/topology frame (e.g. the network_smoke_test poster) as an off-topic visual.

## Part B — GOLDEN SET + kappa/ICC (FOUNDER-GATED — needs human grades) ⏳ TODO
50–100 real artifacts the founder/an expert grades 0–5 per rubric dimension; compute per-dimension
kappa/ICC (≥0.60) between the persona-critic and the human. This proves the critic AGREES with human
judgment across the quality spectrum (not just on the obvious known-bads). Re-compute on any rubric edit.
This part needs the founder's grades — it cannot be self-generated.

### The first step that needs no grading: does a reviewer choose what people chose?
`scripts/reviewer_agreement.py` ($0) takes pairs people already decided ("they liked this one, not that one") and
reports how often each reviewer scored the preferred piece higher. `who` is `founder`, `viewers` or a numbered viewer
(`viewer 1`); anything else is refused, so no model's opinion counts as a person's. A tie is not agreement, and under 8
pairs it says "too few pairs to say". Every piece the founder or a viewer prefers or rejects adds pairs. Both files stay
outside this public repo.
