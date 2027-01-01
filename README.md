# hh.ru job agent (Igor)

Finds hh.ru vacancies that match Anton Ermolenko's profile, filters and ranks them,
writes cover letters, submits applications, and reports to Slack as "Igor".

## Setup

```bash
# Homebrew Python, not Apple's /usr/bin/python3: that build links against
# LibreSSL 2.8.3 and cannot complete a TLS handshake with hooks.slack.com
# (SSLEOFError), so the Slack report could never be posted.
/opt/homebrew/bin/python3.12 -m venv venv
./venv/bin/pip install playwright requests pytest
```

Secrets live in a git-ignored `.env` beside this README rather than in the shell
of a scheduled run:

```bash
printf 'SLACK_WEBHOOK_URL=%s\n' "<webhook>" > .env
chmod 600 .env   # .env is listed in .gitignore
```

Scripts call `env_file.load_env()` (see `src/env_file.py`); a real environment
variable always wins over the file.

hh.ru login (an SMS code is sent to the phone; put the code into a file):

```bash
PYTHONPATH=src ./venv/bin/python hh_login.py --phone +7XXXXXXXXXX --code-file /tmp/hh_code.txt
# then: echo <CODE> > /tmp/hh_code.txt
```

The session is stored in `./.hh_profile`, which is git-ignored.

## Running

```bash
# 1. collect vacancies published in the last 3 days from hh.ru, zarplata.ru
#    and career.habr.com (dedupe via seen_jobs.json, compact package in triage_packet.json)
PYTHONPATH=src:. ./venv/bin/python auto_apply.py fetch --days 3 --pages 2 --max-details 40 --habr

# 2. submit the applications described by letters_batch.json (hh.ru and Habr)
PYTHONPATH=src:. ./venv/bin/python auto_apply.py apply --letters letters_batch.json --habr

# 3. post the Slack report (one chapter per source, including zero-activity sources)
./venv/bin/python post_report.py

# scheduled entry point: fetch -> apply -> report, all three sources
./schedule_run.sh

# manual step (employer questionnaire, captcha) in a visible Chrome window
PYTHONPATH=src:. ./venv/bin/python manual.py --url https://hh.ru/vacancy/140400298
```

`schedule_run.sh` runs headless, defaults to `JOB_PARSER_DAYS=3`, passes `--habr`
to both fetch and apply, and always posts the Slack report after the other
stages (it still exits non-zero if a stage fails). The report covers `hh.ru`,
`zarplata.ru` and `career.habr.com` with found/opened/selected/sent/failed
counts and per-letter statuses, and posts even when no letters were selected.

## One-off vacancy link

`auto_apply.py one` handles one hh.ru or zarplata.ru vacancy link without running
the batch search/apply or changing the schedule. A visible browser is the default.

```bash
# 1. read the vacancy (draft_ready JSON; no journal writes)
PYTHONPATH=src:. ./venv/bin/python auto_apply.py one --url https://hh.ru/vacancy/140400298

# 2. after composing the letter by covering-letter-human, save one letter to
#    {"letters":[{"url":"https://hh.ru/vacancy/140400298","title":"...","text":"..."}]}
#    and show it with its confirmation token (still no send)
PYTHONPATH=src:. ./venv/bin/python auto_apply.py one \
  --url https://hh.ru/vacancy/140400298 --draft /tmp/one_letter.json

# 3. only after explicit confirmation, send with the exact token and draft
PYTHONPATH=src:. ./venv/bin/python auto_apply.py one \
  --url https://hh.ru/vacancy/140400298 --draft /tmp/one_letter.json \
  --send --confirm <draft_token>
```

Every invocation prints one JSON object with `status`, `id`, `message`; diagnostics
and captcha prompts go to stderr. `draft_ready` returns the vacancy; `draft_shown`
returns exact `draft_text` and `draft_token` (first 12 hex chars of SHA-256 over
canonical URL, newline, exact text). Sending is blocked unless the draft text and token match.
`--headless` hides the browser and fails on captcha.

In DSH, follow [ONE_OFF_PROMPT.md](ONE_OFF_PROMPT.md): load `covering-letter-human`,
write the four-paragraph letter in the vacancy language starting with motivation
or role context, develop one documented episode, keep named tools to 1–2 in
natural prose, and avoid arrows, raw fractions and resume labels. Perform its audit and
four self-tests, then run the section 11 confidence gate (regenerate above 70%
for at most three attempts total and keep the lowest-scoring valid candidate),
and show the letter with the audit and attempt records before any send. Only
a standalone `отправь` or `пришли` after the draft confirms it; `да`, `ок`, silence,
emoji, a new link or an edit request do not. A changed draft needs a new token.

Journal duplicates in `applied_log.json` or `seen_jobs.json` (`sent`/`already`)
block before the browser opens; invalid journals fail closed. A send attempt writes
`applied_log.json` first and `seen_jobs.json` second, and records `sent` only after
hh.ru's post-submit DOM confirmation marker. Alert text alone never proves `sent`.
`blocked:captcha` and `blocked:employer_questionnaire` require operator action and
are never retried automatically. `letters_batch.json`, `applications.json`,
`run_meta.json`, the Slack report and the scheduled prompt are untouched.

`fetch` also queries the zarplata.ru RSS feed and merges the results; every record
carries `origin` (`hh` or `zarplata`). zarplata.ru belongs to the hh.ru group and
shares vacancy ids with hh.ru, so a zarplata hit is stored with its canonical
`hh.ru/vacancy/<id>` URL and is deduplicated against hh results by that id. The
feed has one page of about 20 items and its `page` parameter is ignored.

`fetch` and `apply` open a visible browser by default so the operator can clear a
captcha; `--headless` hides it and a captcha then fails the run instead.

Both commands save after every vacancy (`seen_jobs.json`, `applied_log.json`), so a
crash cannot lose work that already cost a page load. Browser teardown is capped by
`HH_CLOSE_TIMEOUT` seconds (default 20) and exits with a warning instead of hanging
the scheduled run. The report reads its counts from `run_meta.json`, written by `fetch`.

## Tests and lint

```bash
./venv/bin/pip install -r requirements-dev.txt   # pytest + pinned ruff
./venv/bin/ruff check .
./venv/bin/python -m pytest tests/ -v
```

CI runs the same two commands on every pull request (and on pushes to `main`):
`.github/workflows/ci.yml`, job `tests + lint`. Lint rules live in `pyproject.toml`;
tests do not need Playwright browsers.

## Branching and pull requests

Direct pushes to `main` are blocked by `.githooks/pre-push`. New features and fixes go
through a branch and a pull request; see [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
git checkout -b feature/<name>
git commit -am "<area>: what changed"
git push -u origin feature/<name>
```

## Layout

- `src/hh_client.py` — Playwright client for hh.ru: login, search, vacancy details, apply; batch and one-off response policies stay separate.
- `.agents/skills/covering-letter-human/` — local skill with the anti-AI-signs checklist, the 4-paragraph letter rules and the style review rules (motivation-first opening, one documented episode, mixed rhythm, no keyword stacks or resume shorthand).
- `CV_GUIDELINES.md` — checklist for the manual CV variants (FinTech / CRM-BI / AI-MedTech), selected outcomes, skills grouping, localization and typography.
- `auto_apply.py` — CLI for the main pipeline: `fetch`, `apply`, and one-off `one`.
- `src/batch.py` — batch fetch/apply orchestration and triage packet building.
- `src/one_off.py` — one-vacancy link flow, draft validation and send gate.
- `src/vacancies.py` — canonical vacancy URLs/ids and draft token.
- `src/journals.py` — fail-closed duplicate guard and journal persistence, including per-item batch writes.
- `src/json_io.py` — shared JSON read/write helpers and tolerant report reader.
- `ONE_OFF_PROMPT.md` — DSH instructions for a single vacancy link and confirmation gate.
- `src/login_flow.py` — shared SMS-code polling and OTP field filling used by both login scripts.
- `hh_login.py` — interactive SMS-code login.
- `manual.py` — visible window for manual steps.
- `post_report.py` — Slack report (all configured sources + cover-letter stats).
- `schedule_run.sh` — scheduled fetch/apply/report entry point.

## Language policy

Code, comments, commit messages, documentation and Slack messages are English.
Cover letter bodies in `letters_batch.json` and `applications.json` stay in the language
of the vacancy (Russian for RU postings), because they are sent to employers verbatim.
Search terms and title filters are Russian strings on purpose: they are matched against
hh.ru content.

## Limitations

- hh.ru captchas are solved by the operator in the visible window; `fetch` and
  `apply` open a visible browser by default for exactly that reason. A headless
  run (`--headless`) fails on a captcha instead of waiting.
- Vacancies with an employer questionnaire need the questions answered before applying.
- Vacancies that require permanent presence outside Russia (for example in Uzbekistan)
  are skipped.
