# Baseline — S0 (feature/zarplata-source @ fa1dbc6)

Measured before any code change on the working tree state of 2026-12-19
(the tree already had uncommitted edits to `SCHEDULED_TASK.md` and
`letters_batch.json`; both were left untouched).

## Labelled validation set

Path: `validation/labels.jsonl` — 114 records (`url`, `title`, `label`,
`reason`, `label_source`): 14 `acceptable`, 100 `rejected`.

There was no pre-existing labelled file in the repo (`validation/`, `data/`,
`tests/fixtures/` hold none; `git status --ignored` shows only run artefacts
and profiles). The set was built from the historical run artefacts:

- `acceptable` — `applied_log.json` status `sent*` (a letter was written and
  hh.ru accepted the response), plus `applications.json` letters.
- `rejected` — `seen_jobs.json` status `seen` (opened in detail, triage wrote
  no letter), plus the `skipped:requires_uzbekistan_residency` log entry.

This is a historical, title-only label set and **not a gold set**: 9 `sent`
ids have no local title and are excluded from the measured set; the labels
carry titles only, no descriptions. The three `already` ids are unlabelled
(not a relevance judgement) and are excluded.

## Baseline metrics (before S1)

| Metric | Value | Source |
|--------|-------|--------|
| `triage_packet_size` | 6 | `triage_packet.json` |
| `triage_packet_chars` | 2400 | sum of 400-char descriptions |
| `llm_requests` | null | not observable: the triage is done by the Harness agent, not a programmatic client |
| `llm_tokens` | null | not observable for the same reason |
| precision | 0.1228 (14 / 114 selected) | `auto_apply.prefilter` on `validation/labels.jsonl` |
| recall | 1.0 (14 / 14 acceptable) | same |
| acceptance_rate | null | last run has `letters_batch.json {"letters": []}` (0 selected) |

Proxy used for the LLM workload: scenario reads of `triage_packet.json`
(`triage_packet_size`), total description characters
(`triage_packet_chars`), and cover-letter requests (`letters_batch.json`
entries, 0 in the last run). No programmatic LLM client exists in the repo,
so request counts are not observable.

Baseline verification commands (pre-change tree):

```
$ ./venv/bin/ruff check .
All checks passed!

$ ./venv/bin/python -m pytest tests/ -q
22 passed in 0.55s
```
