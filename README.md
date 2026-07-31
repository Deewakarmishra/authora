# authora

[![CI](https://github.com/Deewakarmishra/authora/actions/workflows/ci.yml/badge.svg)](https://github.com/Deewakarmishra/authora/actions/workflows/ci.yml)

A self-hosted healthcare **prior-authorization packet-assembly agent**. It pulls
the de-identified chart, retrieves the **governing payer policy**, decomposes it
into individually-checkable **criteria**, finds and **cites** the evidence for
each one, predicts the approval band, and assembles a submittable packet — and
when the payer denies on grounds the chart actually supports, it drafts an
**evidence-cited appeal**. The hard guardrail lives in the data model: a criterion
can be marked *met* **only** with at least one bound citation, and the agent
**never asserts medical necessity** — a clinician attests, behind a non-skippable
human gate. Every record is **Safe Harbor de-identified** on ingest, the audit
trail is hash-chained, and a backtest harness gates citation precision and the
uncited-met count at zero-tolerance.

This is the **Authora** demo in the [Acilox Agent Studio](../demo-studio) — one of
five vertical agents built on a single shared spine (ingest → hybrid retrieval →
agent loop → typed scope contract → policy engine → HITL → audit → eval).

## Problem domain

Prior authorization is the most-hated workflow in American medicine: 94% of
physicians report care delays from it, practices handle ~43 PAs per physician per
week, and roughly 40 staff-hours a week go to the paperwork. The work itself is
mechanical — match the patient's chart against the payer's medical-necessity
policy, criterion by criterion, and assemble the evidence — but it is high-stakes:
a missed criterion is a denial, and a denial appealed late is a denial that
sticks. Meanwhile ~80% of denials that *are* appealed get overturned, so most of
the lost revenue is simply work nobody had time to do.

This repo is a reference implementation of an agent that does the mechanical part
correctly and hands the judgment to a human:

- **Policy retrieval, not guesswork.** The governing policy is matched on
  `(payer, CPT)` structurally — the audited happy path — with a hybrid lexical +
  deterministic-vector fallback for the messy case.
- **Criteria decomposition.** Each policy is a list of checkable criteria
  (`required` / `one_of` group / `threshold`), each with the evidence kind and
  keywords it is judged against.
- **Evidence-bound judging.** For every criterion the retriever searches the
  chart, scoped to the right evidence kind first, and binds the matched
  **locator + quote**. The result is `met` / `unmet` / `unknown` — and `unknown`
  (no data of that kind) is deliberately distinct from `unmet` (looked, not there).
- **The citation guardrail.** A criterion reaches `met` *only* with a bound
  citation; the `reflect` step deletes any `met` that lost its evidence; the eval
  harness counts uncited-met and **it must be 0**.
- **Calibrated prediction — two distinct probabilities.** Required-criteria
  coverage maps to an approval **band** (the chart-coverage bucket the console
  shows), while a separate **payer-approval probability** — a per-payer approval
  prior scaled by coverage — estimates whether the payer will actually approve.
  Keeping them apart is what makes calibration honest: the eval scores the
  probability against realized payer decisions and gates **overconfident-wrong**
  (a ≥0.8 approval prediction that was denied) at 0.
- **Packet + missing items.** The agent lists exactly what goes in the submission
  and exactly what is still outstanding.
- **Clinician attestation gate.** The agent assembles and predicts; it never
  asserts medical necessity. A complete packet is queued for a one-click clinician
  attestation — a non-skippable HITL step.
- **Denial → appeal.** When a payer denies a criterion the chart supports, the
  agent scores an **overturn probability** and — above a tunable threshold — drafts
  an evidence-cited appeal targeting that exact criterion. A weak-grounds denial
  routes to staff instead.
- **Safe Harbor de-identification.** Every clinical record is scrubbed of the 18
  HIPAA identifier classes on ingest; the redaction count is a visible signal.
- **Immutable audit + eval harness.** SHA-256 hash-chained audit; `authora eval`
  reports criterion accuracy, citation precision, route/action/band accuracy,
  packet completeness, appeal yield, and a **calibration reliability curve**
  (predicted vs realized approval per probability bin) with ECE + Brier.
- **Mock-first.** EHR, payer, and notification connectors and the LLM default to
  deterministic mocks, so the whole thing runs end-to-end with **zero API keys.**

## Architecture

```mermaid
flowchart LR
  A[Prior-auth request<br/>CPT · dx · payer] --> B[De-identify chart<br/>Safe Harbor]
  B --> C[Retrieve payer policy<br/>payer × CPT]
  C --> D[Decompose → criteria<br/>required · one_of · threshold]
  D --> E[Find evidence<br/>kind-scoped hybrid match]
  E --> F[Judge<br/>met / unmet / unknown]
  F --> G[Reflect<br/>strip any uncited 'met']
  G --> H[Predict band<br/>+ confidence]
  H --> I[(AuthScope<br/>typed contract)]
  I --> J[Policy engine<br/>first-match-wins]
  J -->|complete + cited| K[Clinician attestation gate]
  J -->|denied + charted grounds| L[Draft evidence-cited appeal]
  J -->|missing / low-confidence| M[Staff task]
  K --> N[(Hash-chained audit)]
  L --> N
  M --> N
  I --> O[Eval harness<br/>zero-tolerance citation gate]
  N --> P[Operator console — the Auth Card]
```

The agent emits a typed **`AuthScope`** — the structured artifact every Studio
agent produces (Tend's `JobScope`, Aftercare's `CaseScope`, Frontline's
`ServiceScope`, Casewise's `MatterScope`, …). It carries the resolved policy, the
per-criterion evaluations with their bound citations, the missing items, the
predicted band + confidence, and (on a denial) the drafted appeal. The policy
engine routes on it; the console renders it as the **Auth Card**; the eval harness
scores it.

## Layout

```
src/authora/
  config/         pydantic-settings + structlog setup
  db/             SQLAlchemy 2.0 base, engine, session_scope, bootstrap
  models/         patients, clinical_evidence, payer_policies, policy_criteria,
                  auth_requests, auth_criteria, auth_criterion_evidence (citation
                  join), auth_decisions, appeals, attestations, review_tasks,
                  eval_runs/cases, audit_logs, policy_definitions/versions
  security/       Safe Harbor de-identifier, Fernet cipher, bcrypt passwords
  contracts/      AuthScope + CriterionEval, Citation, AppealDraft
  providers/      policy selection (mock-first; LLM behind USE_LLM)
  criteria.py     approval prediction, packet assembly, appeal drafting (pure)
  scoring.py      payer-approval probability, band, overturn probability (pure)
  mcp_server.py   optional Model Context Protocol server (read-only prior-auth tools)
  retrieval/      deterministic embeddings + kind-scoped evidence retriever
  agent/          steps (retrieve_policy · decompose · judge · reflect · predict ·
                  assemble · decide), loop (build_auth_scope), runner (route + act
                  + audit)
  policy/         domain-agnostic first-match-wins engine + YAML loader
  services/       hash-chained audit log (write + verify_chain)
  synthetic/      deterministic clinic + requests (seed AND eval ground truth)
  eval/           metrics + backtest harness
  api/            FastAPI console (dashboard, inbox, the Auth Card, staff queue,
                  eval, sources, audit) + Jinja2 + HTMX
  cli/            Typer CLI: version, db-init, demo, eval, serve, worker, mcp

policies/         routing.yaml (mirrors DEFAULT_RULES; per-tenant override)
tests/            unit (de-id, policy, scope/judge, retriever) + integration
```

## Stack

- Python 3.11+ (dev venv on 3.12)
- FastAPI · Uvicorn · Jinja2 · HTMX
- SQLAlchemy 2.0 · Alembic · PostgreSQL 16
- Redis 7 · RQ (production async path; the demo assembles inline)
- pydantic 2 · pydantic-settings · structlog
- cryptography (Fernet) · bcrypt
- httpx · tenacity · PyYAML
- Typer · Rich
- pytest · ruff · black · mypy
- Optional `llm` extra: anthropic · sentence-transformers
- Production add-ons (not needed for the demo): pg_trgm + pgvector (evidence
  retrieval), Epic/Cerner FHIR + HL7v2 ingestion, payer portal / X12 278 gateway

## Quickstart

The demo needs only a local PostgreSQL. No Docker, no Redis, no API keys.

### 1) Set up the environment

```
cp .env.example .env
make install
```

`.env.example` keeps `CONNECTOR_MODE=mock` and `USE_LLM=false`, so the platform
runs end-to-end with deterministic mocks. Point `POSTGRES_*` at any local
Postgres — the demo creates the database if it's missing.

### 2) Seed a synthetic clinic + assemble every packet

```
make demo
```

This rebuilds a clean schema, seeds *Northstar Medical Group* with three payer
policies (Aetna MRI lumbar `72148`, UnitedHealthcare stress echo `93351`, Cigna
colonoscopy `45378`) and 10 prior-auth requests across them — including planted
edge cases: complete packets ready to attest, packets missing a required
criterion, a sparse low-confidence chart, two payer denials whose criteria the
chart actually supports (overturnable → appeal), and a weak-grounds denial the
chart does *not* support (routes to staff) — then assembles each packet end-to-end
and prints the result table (specialty, CPT, payer, criteria met, band,
confidence, action, route). Each clinical record is Safe Harbor de-identified on
the way in.
Re-running is reproducible by default; pass `--keep` to preserve existing data.

### 3) Backtest the agent

```
make eval
```

Backtests over the labeled synthetic corpus and prints the metrics (criterion
accuracy, citation precision, uncited-met, route / action / band accuracy, packet
completeness, appeal yield) plus the **calibration reliability curve** (predicted
approval probability vs realized approval rate per bin) with ECE and Brier, then
loudly flags any citation-guardrail violation, **overconfident-wrong** prediction,
or routing miss.

### 4) Explore the operator console

```
make serve
```

Open `http://localhost:8000`:

- **Dashboard** — requests, packets complete, ready-to-attest, appeals drafted,
  staff queue, PHI redactions.
- **Inbox** → **the Auth Card** — the predicted band up top, then each criterion
  with its status and the **exact chart quote + locator** it is cited to, the
  missing items, and any drafted appeal.
- **Staff queue** — missing-evidence / low-confidence / denial tasks; mark ready.
- **Eval** — the latest backtest, request by request.
- **Sources** — which connectors are live vs. mock, and the Safe Harbor notice.
- **Audit** — the hash-chained log with a chain-integrity check.

## CLI

```
authora --help
authora version
authora db-init                # create the database (if missing) + all tables
authora demo                   # clean rebuild + seed + assemble every packet
authora demo --keep            # seed/assemble without resetting the schema
authora eval                   # backtest over labeled synthetic requests
authora serve                  # run the FastAPI operator console
authora worker                 # RQ worker (production async path)
authora mcp                    # Model Context Protocol server (needs the [mcp] extra)
```

## Routing policy

Autonomy is governed by a first-match-wins policy (`policies/routing.yaml`,
mirroring the built-in `DEFAULT_RULES`). The engine matches a rule's `when` block
against a flat fact dict; an empty `when` always matches, so the last rule is the
default and no match fails safe to a human. `route: auto` means the agent
completed its work (a packet ready for clinician attestation, or an appeal
drafted); `route: hitl` means a human must act first.

```yaml
rules:
  - id: denial-overturnable
    when: { has_denial: true, overturn_likely: true }
    route: auto
    reason: "payer denial with charted grounds — draft evidence-cited appeal"
  - id: denial-weak
    when: { has_denial: true }
    route: hitl
    reason: "payer denial, weak overturn odds — staff decides"
  - id: low-confidence
    when: { confidence_below: 0.6 }
    route: hitl
    reason: "low confidence (sparse chart) — staff review"
  - id: incomplete-packet
    when: { complete: false }
    route: hitl
    reason: "missing required evidence — staff task"
  - id: ready-to-attest
    when: { complete: true }
    route: auto
    reason: "all criteria met + cited — queue for clinician attestation"
  - id: default-review
    when: {}
    route: hitl
    reason: "needs human review"
```

Conditions support exact match plus `_below` / `_above` operators on `action`,
`band`, `complete`, `has_denial`, `overturn_likely`, and `confidence`. Tune
thresholds in `.env` (`AUTO_MIN_CONFIDENCE`, `BAND_HIGH_COVERAGE`,
`APPEAL_OVERTURN_MIN`) or load a per-tenant `PolicyVersion` to override the
defaults without code changes.

## Switching to live connectors

1. Set `CONNECTOR_MODE=live` in `.env`.
2. Fill the relevant placeholders:
   - `EHR_PROVIDER` (`epic` | `cerner` | `hl7v2`) + `EHR_API_KEY`
   - `PAYER_PROVIDER` (`availity` | `x12_278`) + `PAYER_API_KEY`
3. Generate a real `FERNET_KEY`:
   ```
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

Each adapter keeps its mock fallback while its own credential is still a
placeholder, so a partial rollout works without code changes. The de-identifier
runs in every mode — live ingestion is scrubbed before it is ever stored.

## Tests

```
make test                      # unit + integration
```

Unit tests cover the Safe Harbor de-identifier (PHI redaction + age aggregation),
the generic policy engine, the `AuthScope` contract (one-of group accounting,
prediction bands, the reflect guardrail, packet assembly), the kind-scoped,
whole-word evidence retriever, and the scoring + calibration math (payer-approval
probability, band thresholds, overturn ranking, reliability/ECE, the
overconfident-wrong flag). The optional MCP-server test skips cleanly when the
`[mcp]` extra is absent. Integration tests spin up a throwaway `authora_test`
Postgres database, reset to a clean schema each run, seed the synthetic corpus,
assert the pipeline spans ready / staff / appeal outcomes, and hold the eval bar
(**criterion accuracy, citation precision, zero uncited-met, and zero
overconfident-wrong**, plus route / action / band accuracy and appeal yield at
target). They skip automatically if Postgres is unreachable.

## Design notes

- **Citation is the guardrail, enforced in the type and the schema.** A criterion
  is `met` only with a bound `Citation`; `reflect` downgrades any uncited `met`;
  the `auth_criterion_evidence` join persists the proof; the eval harness gates
  uncited-met at 0. The agent cannot "decide" a criterion is met without showing
  the chart line that says so.
- **Coverage and approval are two different probabilities.** Chart *coverage*
  (does the documentation satisfy the policy) is not payer *approval* (will the
  payer say yes). The band is the former; the calibrated probability is the latter
  — a per-payer approval prior scaled by coverage — so the eval scores it against
  realized payer decisions. The gate is **overconfident-wrong = 0**: the agent is
  never ≥0.8 sure of an approval a payer denied. ECE is reported as the calibration
  signal; Brier is reported as context (it is bounded below by outcome variance, so
  near p≈0.5 even a perfectly calibrated model scores ~0.25). Conflating the two
  was the old design's flaw — it scored a coverage number against payer outcomes
  and produced a Brier worse than a coin flip.
- **The agent never asserts medical necessity.** It assembles, cites, and
  predicts; a clinician attests behind a non-skippable gate. That boundary is the
  difference between a useful tool and a liability.
- **`unknown` ≠ `unmet`.** The retriever distinguishes "no data of this kind on
  file" (route to staff to fetch it) from "looked in the right place, not there"
  (a real gap). Sparse charts surface as low-confidence rather than false denials.
- **De-identification runs on ingest, not on display.** Safe Harbor scrubbing
  happens before a record is stored, so the agent only ever reads de-identified
  text — and the per-patient redaction count is a visible compliance signal.
- **Deterministic, recall-first retrieval.** Evidence matching is kind-scoped and
  lexical-first; the deterministic vector backstop only counts when it is strong,
  so hash collisions on short text can't manufacture a false citation. pg_trgm +
  pgvector are the production swap behind the same signature.
- **One corpus, two consumers.** `POLICY_SPECS` + `CASE_SPECS` in
  `synthetic/generator.py` are the single source of truth for the demo seed *and*
  the eval ground truth, so the showcase and the backtest can never silently
  disagree.
- **Audit is a hash chain, not just rows.** Each row hashes the previous row's
  hash plus its own content, so `verify_chain` detects any edit or deletion.

## About this code

Companion demo to the vertical-agent work by
[acilox](https://github.com/Deewakarmishra), part of the
[Acilox Agent Studio](../demo-studio). Distinct from `healthcare-data-integration`
(FHIR/HL7v2 plumbing, not the prior-auth decision loop). For paid implementation,
open an issue.
