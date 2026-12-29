# RatnaCrest AI — Self-Learning System (Levels 1-3)

No model training. Learning = data files the engine reads on every
run, so behaviour improves as real feedback/views arrive. Everything
is plain JSON a human can read and edit. Code: `../learning.py`.
Tests: `../test_learning.py` (synthetic data only in tests).

## Level 1 — Feedback learning (works NOW)
- `feedback.jsonl` — every approve/reject with reason tags
  (framing/hook/captions/length/moment/audio) + clip features.
  Seeded 2026-12-29 with PRASANNA's real seeding verdicts:
  DesiPod/Avinash/Astro framing approved; Amol/JK/Riya v1 rejected
  (framing), v2 approved.
- `preferences.json` — auto-recomputed from feedback: face-width
  target (now 0.443, from approved clips; source-tight >0.55
  excluded), clip-length target, reject-tag counts. Needs >=3
  samples before a target moves.
- `caption_fixes.json` — learned ASR corrections (59 seeded from
  real errors: heero akaadami->Hero Academy, sitanbar->September,
  vijit->visit...). ASR layer applies phrase fixes first, then word
  fixes, on every transcript.
- Record more:
  `python3 learning.py feedback --clip X --verdict reject --tags framing`
  `python3 learning.py fix "wrong words" "Right Words"`

## Level 2 — Views / hook learning (ready, needs views data)
- `classify_hook()` tags every opening: number / question / story /
  shock / mistake / secret / list / plain.
- `weights.json` — hook-type scoring weights, currently NEUTRAL
  (1.0). Engine adds `(weight-1)*10` to moment score. Weights move
  only from real measured views — never synthetic data.
- `performance.jsonl` — clip + hook_type + views + retention.
  Seeded with Raj/Aminder/seeding clips as `pending` (views unknown).
  When views land:
  `python3 learning.py performance --clip X --hook-type number --views 1200 --retention 0.62`
  `python3 learning.py update-weights`
  Update uses Bayesian shrinkage (prior = 8 pseudo-clips at global
  mean, log-views outcome, retention boost, weights clamped
  0.6-1.5) so one viral clip cannot hijack the engine. Proven in
  test with synthetic rows: number 1.108 vs plain 0.858, single
  100k-view outlier only 1.068.
- Website signals: D1 `clip_feedback` table + `POST /api/feedback`
  (download/keep/regenerate/link_request/clip_ready + hook_type),
  admin "Learning signals" block. Download = user kept the clip =
  positive signal; regenerate = negative. This data later feeds
  the same weight update.

## Level 3 — Style learning (works NOW, deepens with creators)
- `styles/*.json` — teacher, podcaster, coach, finance, fitness,
  spiritual, default. Params: clip length window, zoom-punch
  frequency/max, face-width target, caption size/position, hook
  size, keyword pops, silence-cut gap, music BPM.
  Measured references: Raj Shamani clip (46.6s, ~0.82 picture
  changes/s) -> podcaster; Aminder clip (55.3s, ~0.47/s, number
  pops) -> fitness; JK whiteboard -> teacher (gentle zoom,
  readable board); Astro -> spiritual (calm, slow).
- `creators/<name>.json` — per-creator memory: category, style
  overrides, notes (Team Aminder brief, Raj reference seeded).
- Engine use: `engine.py <src> --category podcaster --creator "X"`.
  Style drives moment length window + length scoring, silence cut,
  punch frequency/zoom, framing target, captions, pops, music.

## Honest limits
- L1/L3 improve immediately from PRASANNA's verdicts and measured
  references. L2 does nothing until clips get real views — by
  design, fake data would teach fake lessons.
- Marathi/English-heavy caption garble is an ASR language problem,
  not fixable by dictionary alone (DesiPod still HOLD).
- Every loader fails soft to defaults: learning can never break a
  render. Uniform-scaling guard and framing QC unchanged.
