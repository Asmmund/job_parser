# hh.ru job agent (Igor)

Ищет вакансии на hh.ru под профиль Антона Ермоленко, отбирает релевантные,
пишет сопроводительные письма и отправляет отклики; отчёт публикует в Slack как «Igor».

## Установка

```bash
python3 -m venv venv
./venv/bin/pip install playwright requests pypdf pytest
```

Вход в hh.ru (SMS-код приходит на телефон, код кладётся в файл):

```bash
PYTHONPATH=src ./venv/bin/python hh_login.py --phone +7XXXXXXXXXX --code-file /tmp/hh_code.txt
# затем: echo <КОД> > /tmp/hh_code.txt
```

Сессия сохраняется в `./.hh_profile` (в git не попадает).

## Запуск

```bash
export SLACK_WEBHOOK_URL="https://hooks.slack.com/services/..."

# 1. собрать вакансии за последние 2 суток (кэш seen_jobs.json, пакет triage_packet.json)
PYTHONPATH=src:. ./venv/bin/python auto_apply.py fetch --days 2 --pages 2 --max-details 40

# 2. отправить отклики по письмам из letters_batch.json
PYTHONPATH=src:. ./venv/bin/python auto_apply.py apply --letters letters_batch.json

# 3. отчёт в Slack
./venv/bin/python post_report.py

# ручной шаг (анкета работодателя, капча) — видимое окно Chrome
PYTHONPATH=src:. ./venv/bin/python manual.py --url https://hh.ru/vacancy/140400298
```

## Ветвление и pull requests

Прямые пуши в `main` запрещены — установлен локальный хук `.githooks/pre-push`.
Новая функциональность идёт через ветку и pull request, см. [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
git checkout -b feature/<name>
git commit -am "<area>: what changed"
git push -u origin feature/<name>
```

## Тесты

```bash
./venv/bin/python -m pytest tests/ -v
```

## Структура

- `src/hh_client.py` — Playwright-клиент hh.ru: логин, поиск, детали вакансии, отклик.
- `src/cover_letter.py` — профиль кандидата и шаблон письма.
- `auto_apply.py` — основной пайплайн: fetch / apply.
- `hh_login.py` — интерактивный вход по SMS-коду.
- `manual.py` — видимое окно для ручных шагов.
- `post_report.py` — отчёт в Slack.

## Ограничения

- Капчу hh.ru проходит оператор в видимом окне; headless на массовых откликах блокируется.
- Отклики с анкетой работодателя требуют ответов на вопросы.
- Вакансии с требованием постоянного нахождения вне РФ (например, в Узбекистане) пропускаются.
