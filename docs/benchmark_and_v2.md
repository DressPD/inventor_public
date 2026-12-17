# Benchmark study and version-2 extension: public support

This file documents the masked-panel material that supports Sections 7 and 8 of the manuscript.
It extends the archived software v1.3.0; the archive itself is unchanged.

## What is included

| Path | Content |
|---|---|
| `inventory_llm/trackA.py`, `trackA_extra.py`, `trackA_synthetic.py` | Arms A1-A5 (fill-rate, tuned `(r,Q)`, tuned `(s,S)`, diagnostics), capped `(s,S)` arm A2, arms B1-B3 (TSB, Markov bootstrap, MOQ-aware order-up-to), matched-service estimator, synthetic testbed |
| `inventory_llm/input_guard.py` | Outcome-validity check: reported row count, working-day count and mean daily demand against the uploaded data (20 % tolerance) |
| `scripts/run_trackA*.py` | Benchmark runs on the masked panel: main (`run_trackA.py`), whole-lot rule (`_lots`), further arms (`_extra`), capped arm (`_capped`), release-rule screens (`_screens`), synthetic testbed (`_synthetic`) |
| `prompts/system_prompt_v2.txt` | Frozen version-2 system prompt (states the ordering rules) |
| `outputs/trackA/masked*`, `outputs/trackA/synthetic` | Arm curves, per-item tables and reports of the benchmark study |
| `outputs/v2/masked/v2-m1..m3/` | Version-2 policies (`output.json` per pair, merged over the original run and its re-runs) and `summary.json` with the version-1 comparison |
| `outputs/v2/guard_masked.json` | Result of the input check on the stored version-1 runs |
| `tests/test_trackA*.py`, `test_baseline_arms.py` | Unit tests of the arms and the estimator |

## Reproduce (no credentials, no LLM calls)

```
python scripts/run_trackA.py --panel masked          # arms and matched-service reports
python scripts/run_trackA_lots.py --panel masked     # whole-lot (r,nQ) rule
python scripts/run_trackA_extra.py --panel masked    # arms B1-B3, both release rules
python -m pytest tests/test_trackA.py tests/test_trackA_extra.py tests/test_baseline_arms.py
```

The version-1 policies are the stored runs `outputs/runs/run-m1..m3`.

## What is not included

- The industrial panel and every output derived pair by pair from it (confidential).
- The platform runner and its endpoints; version-2 policies were generated with it, so the
  generation step is not reproducible from this repository. Replay and scoring are.
- Raw platform responses, prompts with embedded data and rejected attempts (local only).

## Caveats

Version-2 policies come from three generations per panel with re-runs of pairs for which the
platform returned no policy; the first-pass share is in the manuscript (Section 8). The
benchmark study is exploratory and its arms were added after the version-1 results were known
(protocol deviations 10-14 in `docs/track_a_protocol.md` of the project repository).

## Pre-push gate and data protection (2026-12-18)

- `scripts/prepare_public_release_v2.py --apply` strips the real-panel entry from the copied `run_trackA*.py` and aborts if the leak scan finds a hit.
- `scripts/release_gate.py --public ../inventor_public` runs the tree and history leak scans, the metadata check, `verify_public.py` and the benchmark tests in a clean copy, and requires a completed `docs/release_approval_record.md`. It never pushes or tags.
- `scripts/release_reid_check.py --panel <csv>` is a blind attack on the masked CSV. On the masked panel it recovered the per-pair scale factor for 366 of 411 pairs (89%) from the public file alone, and 47% of (date, lead time) observations occur in exactly one pair. Scale masking is therefore weak; dates, lead times and plant structure are unchanged. The panel is already public in earlier tagged releases. Decision on disclosure, re-masking or withdrawal is open; see `docs/release_approval_record.md`.
- The public history (76 published commits) scans clean. The local release commit was recreated on top of `origin/main` so that the real-data file name never enters the history.
