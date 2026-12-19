# Changes — feature/zarplata-source (S0 → S4 + description scoring)

## What changed

### A. Deterministic matching and prefiltering
- `src/matching.py`: `Vacancy`, `MatchResult`; hard rejects with a reason per
  category (junior/assistant, sales/BDM, marketing/PR, non-IT domain,
  missing experience: АБС, карточный процессинг, ERP, ITIL, Битрикс24,
  кредитный риск/антифрод, …; work format, language) plus engineering-only IC
  and role-level checks; six-part score breakdown (`role`, `domain`, `skills`,
  `seniority`, `format`, `language`); `rank()` orders by score and truncates.
- `auto_apply.py`: `prefilter()` and `score()` remain as wrappers over
  `matching`; `fetch_area()` records every decision with reasons in
  `match_results.json`; `build_packet()` ranks, caps at `--packet-limit`
  (default 25) and keeps `breakdown` in each packet item.

### B. LLM workload reduction
- `src/triage_cache.py`: `TriageCache` keyed by
  `sha256(vacancy_id | profile_hash | prompt_version)` with a content hash of
  title + first 400 description chars and a 14-day TTL; CLI
  `python src/triage_cache.py --reject <ids>` records agent rejections.
- `auto_apply.py fetch` skips vacancies with a cached `rejected` decision for
  unchanged content and writes `triage_packet_size`, `triage_packet_chars`,
  `llm_requests`, `llm_tokens`, `rejected`, `skipped_by_triage_cache`, `scanned`
  into `run_meta.json`. No programmatic LLM client was added (DeepSeek-only rule).

### C. Reporting refactor
- `src/reporting.py`: all reporting logic (`build_blocks`, `build_payload`,
  `status_icon`, `vacancy_id`, `SOURCE_NAMES`, `source_label`, `SourceStats`,
  `aggregate`, `validate_payload`, `main`). One Slack message, chapters in
  `SOURCE_NAMES` order, zeros and `n/a` for zero-vacancy sources, totals
  section, non-sent outcomes context block, `text` fallback.
- `post_report.py`: thin wrapper (`from reporting import main; sys.exit(main())`).

### D. Tests and docs
- New/updated: `tests/test_matching.py`, `tests/test_triage_cache.py`,
  `tests/test_reporting.py`, `tests/test_auto_apply.py`.
- `validation/labels.jsonl`, `validation/measure.py`,
  `validation/triage_packet.baseline.json`, `validation/payload.sample.json`,
  `BASELINE.md`, `CHANGES.md`, `STAGE_REPORT.md`, `stage_status.json`.

### E. Description-based scoring (follow-up)
- `src/matching.py` now uses full vacancy descriptions when present:
  - Boundary-aware title/domain matching for short tokens (`intern` vs
    `Internal`, `sales` vs `Salesforce`, `erp` vs `Enterprise`, `би` vs
    `mobile`, `ит`/`ии`, `bim`/`cim`), via `TITLE_PATTERNS` and `DOMAIN_RULES`.
  - Full-description rules/patterns for sales/BDM, marketing/PR,
    junior/assistant, pure IC engineering, non-IT domains, missing experience
    (Forex/CFD, 1C, ERP requirement, ITIL, Bitrix24, АБС, card processing,
    credit risk/antifraud), mandatory work format/location, and required
    German level. Generic mentions such as marketing/sales departments,
    `junior` as a benefit, or `ERP` in an alternative list do not reject.
  - A full description must contain an IT/technical-delivery domain signal
    (`it`, `crm`, `data`, `ai_ml`), so fintech/e-commerce business roles with
    no IT context are rejected as `non_it_domain`.
  - Six-part breakdown uses the description (`skills`, `format`, `language`;
    `формат` now recognises both `удален` and `удалён`).
- `auto_apply.py fetch` re-evaluates the full vacancy after `client.details()`,
  replaces the title-only decision in `match_results.json`, drops
  description-rejected vacancies from `candidates.json` and
  `triage_packet.json`, and reports description rejection reasons in
  `run_meta.json`.
- `validation/descriptions.json`: 80 public hh.ru descriptions keyed by URL
  (74 historical labelled rows + the 6 local candidates). All 14 positives
  and 66 negatives have descriptions; 34 historical negatives lack descriptions
  (captcha/403) and still use title-only fallback.
- `validation/measure.py` reports title-only vs description-based precision and
  recall on all 114 labels and on the 80 described rows.
- Backups preserved: `validation/triage_packet.baseline.json` (pre-S1, 6
  vacancies), `validation/triage_packet.pre_description.json` (pre-description,
  2 vacancies). `triage_packet.json` was regenerated from `candidates.json`
  using the description matcher (0 accepted out of 6).
- Tests added for description rejects, alternative-list/generic-mention safety,
  boundary-aware tokens, domain-fit gate and ranking, German level handling,
  and post-details re-evaluation in `cmd_fetch`.

## Baseline vs after (same 6-vacancy sample, 114-label set, 80 described rows)

| Metric | Baseline (S0) | Title-only (S4) | Description-based (current) |
|---|---|---|---|
| `triage_packet_size` | 6 | 2 | 0 (−100% vs S0) |
| `triage_packet_chars` | 2400 | 800 | 0 (−100% vs S0) |
| packet JSON chars | 3475 | 1326 | 2 |
| all 114 precision | 0.1228 (14/114) | 0.3889 (14/36) | 0.6087 (14/23) |
| all 114 recall | 1.0 (14/14) | 1.0 (14/14) | 1.0 (14/14) |
| 80 described precision | 0.1228 | 0.4667 (14/30) | 0.8235 (14/17) |
| 80 described recall | 1.0 | 1.0 | 1.0 (14/14) |
| `llm_requests` | null | null | null (not observable) |
| `llm_tokens` | null | null | null (not observable) |
| acceptance_rate | null | null | null (last run has 0 letters selected) |
| `ruff check .` | pass | pass | pass |
| `pytest` | 22 passed | 70 passed | 96 passed |

Provenance: `validation/labels.jsonl` is a historical, title-only label set,
**not a gold set**. `validation/descriptions.json` was fetched read-only from
public hh.ru vacancy pages (plus the 6 existing `candidates.json` snapshots);
no live `auto_apply.py fetch` was run. The remaining 6 accepted rows in the
114-label set are undescribed negatives whose titles are generic IT/project
titles; they are the title-only fallback, not description-scored decisions.

## Commands and observed output (final tree)

```
$ ./venv/bin/ruff check .
All checks passed!                                   # exit 0

$ ./venv/bin/python -m pytest tests/ -q
96 passed in 0.50s                                   # exit 0

$ PYTHONPATH=src:. ./venv/bin/python validation/measure.py
before_packet:  triage_packet_size 6, triage_packet_chars 2400, triage_packet_json_chars 3475
after_packet:   triage_packet_size 0, triage_packet_chars 0, triage_packet_json_chars 2
reduction_pct:  size 100.0, chars 100.0
after_candidates: candidates 6, candidates_accepted 0, packet_after_size 0
labelled:       114 rows, 14 positives, selected 23, TP 14, precision 0.6087, recall 1.0
labelled_title_only: 114 rows, selected 36, TP 14, precision 0.3889, recall 1.0
labelled_described: 80 rows, 14 positives, selected 17, TP 14, precision 0.8235, recall 1.0
labelled_described_title_only: 80 rows, selected 30, TP 14, precision 0.4667, recall 1.0   # exit 0

$ ./venv/bin/python post_report.py --dry-run
# exit 0; valid Block Kit payload, validate_payload() == []
```

## Known limits

- No live `auto_apply.py fetch`, live hh.ru application, or Slack post was run
  in this follow-up. Both sources remain covered by `tests/test_auto_apply.py`.
- 34 historical negatives still have no description because public hh.ru pages
  returned captcha/403; their title-only decisions remain unchanged, so the
  all-114 precision (0.6087) is lower than the described-subset precision
  (0.8235). Do not bypass captcha to fill them.
- Three described negatives remain accepted: `140290559` Product Owner /
  Владелец Продукта, and duplicate Service Plus listings `140185449` and
  `139976874` whose description is identical to accepted `140407072`; these
  are historical-label/noise limits, not rule failures.
- Description rules are deliberately phrase-based to avoid false rejects;
  unusual rephrasings may still slip through. Recheck new patterns against the
  labelled set before broadening them.
- Triage cache only skips vacancies the agent explicitly records as rejected;
  with no recorded entries the packet is unchanged by the cache.
- `seen_jobs.json`, `applied_log.json`, `applications.json` were not modified.
- Pre-existing uncommitted edits to `SCHEDULED_TASK.md` and `letters_batch.json`
  were left as found.
