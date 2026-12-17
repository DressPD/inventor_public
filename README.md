# InventOR

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.22262051.svg)](https://doi.org/10.5281/zenodo.22262051)

This repository contains a confidentiality-screened research release.

**Author-accepted study limitations (current repository snapshot).** The author
proceeds using the supplied data as study input. Source data grain/additivity and
demand semantics remain unverified. Technical screening, tests and replay do not
establish anonymity, privacy/confidentiality protection or publication/release
rights. The manuscript retains these qualifications. Published archives/tags
remain unchanged; this status is not certification of scientific or legal clearance.

- Paper preprint (version 3; not a peer-reviewed journal article): https://doi.org/10.5281/zenodo.23628463
- Software release v1.3.0 (separate archive): https://doi.org/10.5281/zenodo.23627916

## Working manuscript revision — 29 October 2026

The current sources/PDF prepare a fresh Computers & Industrial Engineering
submission, not an ESWA revision, transfer, or newly published preprint. They
emphasize reproducible industrial evidence and trajectory validation, not a new
optimization algorithm. The n=346 original results and n=338 same-panel six-run
comparison remain distinct; stronger classical baselines, Plant C losses and
service trade-offs are retained. Runtime, fees and planner savings were not measured.
The working revision differs from archived preprint v3; software v1.3.0 and
archives/tags/DOIs remain unchanged. Private submission files and the completed
declaration are not exported. Preparation/replay does not certify acceptance,
anonymity or publication rights. No archive update or submission occurs here.

## Separately identified secondary support — 29 October 2026

The working revision credits Yan–Ji, SimGPT and InvEvolve (arXiv v4 preprint),
within inspected preview/abstract access limits. `docs/secondary_admission.md`
documents an offline strict-MOQ/capacity intervention reusing frozen policies,
a conditional admission invariant and independent finite-state/counterexample
tests. `outputs/secondary_admission/` contains separate detailed results.
No primary result, archived version, tag or DOI is replaced. No service,
optimality, human-benefit, anonymity or publication-rights guarantee follows.

```sh
python3 -B -S scripts/build_secondary_admission.py --dest /absolute/absent/scratch
```

This is training-free candidate screening, not reconstruction of proprietary
inference. The original frozen numerical replay remains distinct below.

## Reproducibility levels

The public synthetic benchmark fully reproduces the released software method:
fixture generation, schema handling, calendar repair, eligibility, policy-artifact
parsing, and deterministic policy simulation. It runs offline with a fixed seed
and no credentials or network access.

Three distinct reproducibility levels apply:
1. Synthetic demonstration: software checks, not industrial evidence.
2. Masked numerical replay: the masked panel and frozen artifacts
   reproduce the six-run table and Figures 2--4 offline, without credentials.
3. Original confidential analysis and fresh LLM generation: not publicly
   regenerable; aggregate evidence is supplied for audit. Original unmasked
   source rows and the private inference deployment are not released.

## Replication on the masked release

The masked version of the study panel contains
233,078 daily records and 411 plant-material pairs
(`data/masked_release/masked_inventory_panel.csv`). Plants are labelled PL1, PL2 and PL3 (corresponding to
Plants A, B and C of the manuscript), material identifiers are pseudonymized,
and quantities are multiplied by secret per-pair factors while unit prices use
reciprocal factors (economic products survive before rounding); the
factors, the salt and the source data are not released. Dates and plant
structure are unchanged.

The panel is pseudonymized, not demonstrated anonymous. The per-pair scale factors are not secret in effect: because the source quantities are whole units, a blind test on the public file alone recovered the factor for 366 of 411 pairs (89%), so absolute quantities and unit costs can be reconstructed for most pairs. Exact dates, lead-time
sequences, normalized demand, stable identifiers and invariant economics retain
linkage and attribute-disclosure risk. The 233,078 rows form 220,017 pair-date
groups; 12,036 repeated groups across 62/411 pairs have unvalidated additive grain.
The frozen pipeline sums signed daily demand then takes its absolute value and
retains last-row context. Request-versus-fulfilled-issue meaning, sign/context rules
and stock timing need source-owner validation; no deduplication occurred. Ranking
effects are unknown. See `docs/methodology.md`.

- `outputs/runs/mf-01`, `mf-02`, `mf-03`, `mf-noerp` hold the frozen policies of
  the original runs, rescaled to the masked panel (`output.json` only).
- `outputs/runs/run-m1`, `run-m2`, `run-m3` hold three fresh LLM generations on
  the masked panel with the unchanged prompt (policy, metadata and prompt per
  material; session identifiers are replaced by a hash prefix and the raw
  platform responses are not released). Run m1 produced 364 and
  runs m2 and m3 produced 365 of the 365 policies; 38 records of run m1 carry a
  `runner_hash_amendment` (authentication handling only; the original hash is in
  `runner_code_sha256_original`).
- `outputs/masked_replication_evidence.json` is the scored replication
  (`python3 scripts/build_masked_replication_evidence.py`, offline).
- `outputs/six_run_evidence.json` intersects all six runs and all seven
  comparators on 338 valid pairs. O1*--O3* are rescaled original policies;
  M1--M3 are fresh masked generations, not independent industrial datasets.
- `python3 scripts/build_six_run_report.py` generates Figures 2--4 and
  `manuscript/Six_Run_Table.tex` from that evidence.

Scoring needs only the standard-library simulator, no network or credentials.
The three masked runs reproduce the original pattern: the LLM is 11--12% cheaper
than the ERP-derived parameters and 5--6%, 7--9% and 16--18% costlier than the
history-only, Croston/SBA and empirical-quantile code arms on their own cohorts.
Matched cost ratios compare fresh masked policies with rescaled frozen policies,
not with untransformed confidential costs. On the common 338-pair cohort, costs
are 11.1--12.3% below ERP and 4.9--6.4%, 7.2--8.7%, and 16.8--18.4% above
history-only, SBA, and empirical policies. Mean fill is 98.1--98.4%, but
volume-weighted fill is only 76.3--76.5%; costs are not compared at equal service.
Capacity clipping can produce orders below MOQ. The original study's proprietary
inference cannot be rerun publicly. Optional commercial candidates use a different
protocol and do not extend the frozen paper evidence.

## Release Contents

- deterministic synthetic inventory data generated from a fixed seed;
- a credential-free execution pipeline for preprocessing, policy parsing, and simulation;
- anonymized aggregate evidence from three full runs (Runs 1--3) with the final system prompt, an ablation run without ERP planning parameters, hard-limit replay, capacity-trajectory, information-asymmetry and Plant C calendar sensitivity analyses;
- manuscript source, figures, references, highlights, and compiled PDF; and
- prompt specifications documenting the intended LLM interaction.

No unmasked operational row, original material identifier, credential,
private inference adapter, or private runtime metadata is included. The masked
panel and masked-run outputs use pseudonymized identifiers and scaled quantities.

## Quick Start

Python 3.10 or newer is sufficient. The public synthetic path uses only the
standard library and makes no network calls.

Exact hash-identical masked replay is verified with **Python 3.14.9**. Other
interpreters can produce last-bit floating-point differences: Python 3.9 changed
69 aggregate-fill values in `outputs/six_run_evidence.json` during verification.
That is not a new experiment or a change to the frozen evidence. Use the verified
runtime for `verify_public.py --recompute` when exact file hashes are required.

```bash
python3 -m inventory_llm.synthetic_demo
python3 -m unittest discover -s tests -v
python3 scripts/verify_public.py --recompute
```

Before tests/demo/replay on a fresh snapshot, run
`python3 -B -S scripts/verify_public.py --strict`. Strict mode rejects unlisted
files and symlinks, except local `.git` administration; normal mode permits local
generated outputs. Neither mode certifies privacy or release rights.

The demo recreates `data/synthetic_inventory.csv` with seed `20260718`, builds
three explicitly synthetic candidate artifacts, parses them, and evaluates the
candidate, SAP-derived, and SAP-SLT-informed OR arms. Detailed local outputs are
written to `outputs/synthetic_demo/` and ignored by Git.

The committed fixture summary is `outputs/synthetic_demo_summary.json`. It is a
software demonstration, not study evidence and not an LLM evaluation. A matching
result confirms deterministic public-method reproduction, not regeneration of
the confidential-study results.

## Study Evidence

`outputs/agentic_policy_backtest_summary.json` contains aggregate-only results
from the confidential study cohort. It includes cohort aggregates, anonymized
plant aggregates, demand-concentration sensitivity, shortage totals, and paired
diagnostics. It contains no material rows or failure lists.

`outputs/review_evidence.json` records common-feasibility, outlier, working-day
primary, and calendar-day-arrival sensitivity evidence. `outputs/run_manifest.json` records
aggregate integrity hashes and unavailable inference metadata. `outputs/three_run_evidence.json`
reports aggregate-only policy distribution summaries for the three full runs; it does not
establish verification of the deployed model identifier or inference settings.
`outputs/primary_evidence.json` holds the primary hard-limit replay results for all arms
(including cost decomposition, plant and regime groups, shortage-penalty and calendar
sensitivities), `outputs/information_asymmetry_evidence.json` the ERP-information comparisons
and the ablation without ERP planning parameters, `outputs/capacity_trajectory_evidence.json`
the storage-limit trajectory checks, and `outputs/plantc_calendar_sensitivity.json` the Plant C
calendar sensitivities.

The study inference stage cannot be rerun publicly. It depended on confidential
operational data and a private enterprise LLM deployment. The aggregate evidence
is auditable against the published integrity record, but not independently
regenerable from this repository. Masked six-run replay is independently
reproducible. See `docs/methodology.md` and
`docs/public_demo.md`.

## Manuscript

The reviewed manuscript is available at `manuscript/main.pdf`. Rebuild it with:

```bash
cd manuscript
pdflatex -interaction=nonstopmode -halt-on-error Figure_1_Workflow.tex
pdflatex -interaction=nonstopmode -halt-on-error Figure_2_Cost_Decomposition.tex
pdflatex -interaction=nonstopmode -halt-on-error Figure_3_Segments.tex
pdflatex -interaction=nonstopmode -halt-on-error Figure_S1_Three_Run_Reproducibility.tex
pdflatex -interaction=nonstopmode -halt-on-error main.tex
biber main
pdflatex -interaction=nonstopmode -halt-on-error main.tex
pdflatex -interaction=nonstopmode -halt-on-error main.tex
```

## Repository Layout

```text
data/synthetic_inventory.csv                  deterministic synthetic fixture
inventory_llm/core.py                         data, baselines, simulator
inventory_llm/policy_backtest.py              policy-artifact parser/reference backtest
inventory_llm/synthetic_demo.py                offline public pipeline
outputs/agentic_policy_backtest_summary.json  anonymized study aggregates
outputs/review_evidence.json                  aggregate review evidence
outputs/run_manifest.json                     aggregate integrity manifest
outputs/three_run_evidence.json               aggregate three-run evidence
outputs/primary_evidence.json                 primary hard-limit replay evidence
outputs/information_asymmetry_evidence.json   ERP-information comparisons and ablation
outputs/capacity_trajectory_evidence.json     storage-limit trajectory checks
outputs/plantc_calendar_sensitivity.json      Plant C calendar sensitivities
outputs/synthetic_demo_summary.json            synthetic aggregate demo
manuscript/                                    article source and PDF
prompts/                                       intended prompt specifications
tests/                                         offline regression tests
```

## Optional commercial candidates

Prepare a manual ChatGPT/Claude handoff, validate final JSON locally, or preview
an OpenAI/Anthropic hosted-execution request offline:

```bash
python3 -S -m inventory_llm.commercial prepare --csv data/synthetic_inventory.csv --pair SYN_A__MAT_SMOOTH --dest commercial_workspaces/handoff-01
# Save the service's final JSON as commercial_workspaces/handoff-01/candidate.json.
python3 -S -m inventory_llm.commercial validate --bundle commercial_workspaces/handoff-01 --candidate commercial_workspaces/handoff-01/candidate.json --csv data/synthetic_inventory.csv --dest commercial_workspaces/check-01
python3 -S -m inventory_llm.commercial generate --bundle commercial_workspaces/handoff-01 --provider openai --model gpt-4.1 --dest commercial_workspaces/preview-01
```

No upload or paid call occurs without `--live --allow-upload --allow-paid` and
environment credentials. Only selected normalized training rows and allowlisted
parameters leave your computer. Never upload a complete source panel or held-out
rows. Every output destination must be fresh and under `commercial_workspaces/`
(ignored by Git). No generated code runs locally.

See [commercial alternatives](docs/commercial_alternatives.md) for manual/API
instructions, compatible models, retention and billing. Live transport requires
POSIX fork in a single-threaded process; manual/offline use remains portable.
These candidates are not paper evidence, proprietary-inference replication or
guaranteed optima. Human approval remains necessary; clipped replay cannot prove
joint MOQ/capacity feasibility.
