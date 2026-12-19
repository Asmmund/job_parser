# Stage S5 — Description-based scoring follow-up

## Status
completed

## Changes
- `src/matching.py`: boundary-aware short-token matching (`TITLE_PATTERNS`,
  `DOMAIN_RULES`), full-description rejects for wrong role/domain/format/
  language, `engineering_ic`, technical-domain gate, description-based
  six-part score breakdown.
- `auto_apply.py`: `cmd_fetch()` re-evaluates after `client.details()` and
  updates `match_results.json`, `candidates.json`, `triage_packet.json` and
  `run_meta.json` rejection counts with description decisions.
- `validation/descriptions.json`, `validation/measure.py`: 80 public hh.ru
  descriptions (14/14 positives, 66/100 negatives described), title-only vs
  description-based measurement.
- Tests: description rejects, generic-mention safety, boundary tokens,
  domain-fit gate/ranking, German level, post-details fetch filtering.
- `CHANGES.md`: follow-up changes, measured results, known limits.

## Verification
- `./venv/bin/ruff check .`: exit 0, All checks passed!
- `./venv/bin/python -m pytest tests/ -q`: exit 0, 96 passed in 0.50s
- `PYTHONPATH=src:. ./venv/bin/python validation/measure.py`: exit 0;
  packet 6 → 0 vacancies (−100% vs S0; 2 → 0 vs title-only S4),
  all-114 precision 0.6087 (title-only 0.3889), described 0.8235
  (title-only 0.4667), recall 1.0, 0/6 current candidates accepted.
- `./venv/bin/python post_report.py --dry-run`: exit 0; valid Block Kit
  payload, `validate_payload() == []`.

## Metrics
- triage_packet_size: 0 (S0 baseline 6; S4 title-only 2)
- triage_packet_chars: 0 (S0 baseline 2400; S4 title-only 800)
- llm_requests: null (not observable: Harness agent does triage, no programmatic client)
- llm_tokens: null (same)
- precision: 0.6087 all 114 labels (title-only 0.3889); 0.8235 on 80 described rows (title-only 0.4667)
- recall: 1.0 (14/14)
- acceptance_rate: null (0 letters in last run)

## Blockers
- none

## Risks / skipped
- No live `auto_apply.py fetch`, live application or Slack post was run.
- 34 historical negatives lack descriptions (captcha/403); they remain
  title-only fallback (6 still accepted).
- Three described negatives remain accepted: Product Owner `140290559` and
  duplicate Service Plus `140185449`/`139976874` (identical description to
  accepted `140407072`).
- Existing runtime artefacts (`seen_jobs.json`, `applied_log.json`,
  `applications.json`) were preserved.

## Next
stop
