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

### Written for the personas added since, never run (synthetic)
- **nadia** — a story whose last spoken line is writing advice phrased as a statistic ("to put a concrete number on it: ...").
- **dev** — a 15-minute mortgage-rates episode that says "as the chart on your screen shows", lists rate facts with no
  worked monthly payment, holds a 6-second silence at 7:10, and ends on an unrelated line.
- **grace** — a 5-minute bedtime story with a chase, a rising drum bed and a screech at 3:40, a "did you know" fact, and a
  "find out next time" ending.
- **rosa** — a 30-second sourdough short that opens on a molecular diagram, shows a pizza at 0:12, claims long fermentation
  makes bread gluten-free, carries a garbled shop sign, and ends on a definition.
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
