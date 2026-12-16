# Contribution workflow

All new features and fixes go through a pull request. `main` is protected locally by
`.githooks/pre-push`, which rejects any push whose destination is `refs/heads/main`.

## Steps

```bash
git checkout main && git pull
git checkout -b feature/<short-name>
# ... work ...
git add -A && git commit -m "<area>: what changed and why"
git push -u origin feature/<short-name>
```

Then open a pull request against `main` and merge it there. Do not reintroduce a direct
push to `main` by passing `--no-verify`: the hook exists because `main` must stay deployable.

## Branch names

- `feature/<name>` — new capability
- `fix/<name>` — defect
- `chore/<name>` — tooling, docs, dependencies

## Pull request checklist

- [ ] Scope is one feature or one fix, no unrelated changes
- [ ] `./venv/bin/ruff check .` passes locally
- [ ] `./venv/bin/python -m pytest tests/ -v` passes locally
- [ ] No secrets, tokens or personal data in the diff (see `.gitignore`)
- [ ] Behaviour change is stated in the PR description: what was, what is now
- [ ] Failure mode is described: what happens if this breaks

## CI on pull requests

`.github/workflows/ci.yml` runs on every pull request (and on pushes to `main`):
`ruff check .` and `pytest tests/ -q` on Python 3.12. Install the same tools with
`./venv/bin/pip install -r requirements-dev.txt` and run both commands before
pushing; the PR is not ready to merge while the `tests + lint` job is red.

## Data and secrets

`SLACK_WEBHOOK_URL` and the hh.ru session (`./.hh_profile`) stay out of git. Runtime
state (`seen_jobs.json`, `applied_log.json`) is local only.
