# Daily hh.ru search and applications — scheduled task

Committed copy of the schedule prompt that drives the daily runs. The source of
truth is the scheduler (automation id `aut_28acf08fb001TEqgzmcaRzt8m6`); change the prompt there and update this file in the same change.

| Field | Value |
|-------|-------|
| Title | Ежедневный поиск и отклики на hh.ru для Антона |
| Schedule | `DTSTART;TZID=Europe/Moscow:20261216T090000` · `RRULE:FREQ=DAILY;BYHOUR=9,18;BYMINUTE=0;BYSECOND=0` — every day at 09:00 and 18:00 Moscow time |
| Status | active |

## Prompt

```
Запусти ежедневный цикл поиска вакансий hh.ru и откликов от имени Антона Ермоленко.

Рабочая папка: /Users/password123/www/hh-agent
Slack-вебхук: SLACK_WEBHOOK_URL (username Igor). Браузер запускай ВИДИМЫМ (по умолчанию), чтобы оператор мог пройти капчу.

Шаги:
0. Обнови код до актуального main: `cd /Users/password123/www/hh-agent && git fetch github && git checkout main && git pull --ff-only github main`.
1. `cd /Users/password123/www/hh-agent && PYTHONPATH=src:. ./venv/bin/python auto_apply.py fetch --days 2 --pages 2 --max-details 40 --out candidates.json`
   Уже включены: фильтр «опубликовано за 2 суток» (search_period=2), пропуск вакансий с уже отправленным откликом и кэш решений seen_jobs.json (повторно не тянет детали).
2. Прочитай triage_packet.json — это компактный пакет (id, title, company, salary, 400 символов описания). Сделай ОДИН проход релевантности по нему: оставь только роли уровня Delivery Manager / Solution Manager / Technical Product Owner / руководителя проектов (14 лет IT, PMP, FinTech, CRM/BI-миграции, AI/ML delivery, команды до 30). Отклони sales/BDM, чистый IC-разработку, маркетинг/PR, junior, а также роли с обязательным опытом, которого нет (АБС, карточный процессинг, ERP, ITIL, Битрикс24, кредитный риск/антифрод).
3. Для отобранных напиши письма: BLUF, ровно 2 абзаца, 150–180 слов, язык вакансии, только факты из профиля Антона, без выдумок. НЕ пиши про отсутствие опыта и не вставляй оговорки вида «не работал с АБС / ГОСТ 34 / 223-ФЗ / SAP / C# / Flutter / iiko / release-менеджментом» — вместо этого сразу называй аналогичный опыт из резюме Антона (какие задачи, роли, результат, домен он вёл) и показывай, как это переносится на требования вакансии. Если прямого аналога в резюме нет — эту тему не упоминай и не заявляй, а опирайся на ближайший реальный опыт. Если у вакансии есть вопросы работодателя, заполни их фактами из профиля (оклад — «обсуждаем структуру оклад + бонус после уточнения зоны ответственности»; если работодатель прямо пишет, что бонусов нет, — «обсуждаем структуру оклада после уточнения зоны ответственности»).
   ПЕРЕД тем как писать, загрузи локальный скилл `covering-letter-human` (skill tool; если недоступен — прочитай /Users/password123/www/hh-agent/.agents/skills/covering-letter-human/SKILL.md) и следуй его чек-листу. Цель — чтобы текст не содержал признаков сгенерированного текста по эссе Википедии «Признаки сгенерированности текста»: никаких пустых общих фраз и рекламных превосходных степеней («богатый опыт», «комплексный подход», «ключевая роль», «идеальный кандидат», «играет важную роль», «в современном мире», «важно отметить», «в заключение», «подводя итоги», «таким образом»); никаких антитез «не просто X, а Y» и «не только… но и…», искусственных троек и одинаковых по длине предложений; минимум длинных тире и скобок; никаких служебных фраз ассистента («Конечно», «Вот черновик», «Надеюсь, это поможет», «Дайте знать, если…») и дисклеймеров («на момент моего обучения», «по состоянию на…»); никакого Markdown, жирного шрифта, списков и эмодзи — только обычный текст абзацами. Не выдумывай факты, цифры, компании, ссылки и личные истории ради «человечности» — конкретика берётся только из резюме Антона и текста вакансии. После черновика ОБЯЗАТЕЛЬНО сделай отдельный проход проверки по чек-листу скилла, перепиши все подозрительные места на конкретные действия и результаты из профиля и только потом сохраняй письмо. Проверь: 2 абзаца, 150–180 слов, язык вакансии, нет выдумок, нет фраз об отсутствии опыта.
4. Сохрани письма в letters_batch.json: {"letters":[{"url":..., "title":..., "text":...}]} и запусти:
   `PYTHONPATH=src:. ./venv/bin/python auto_apply.py apply --letters letters_batch.json`
   Если hh.ru показал капчу — попроси оператора решить её в открытом окне и дождись, затем повтори отклик.
5. Отправь в Slack одно сообщение от Igor: сколько найдено за 2 суток, сколько отобрано, сколько откликов отправлено, список со ссылками и статусами (`post_report.py` как шаблон).
6. Отчитайся коротко: найдено / отобрано / отправлено / ошибки.

Ничего не выдумывай: не откликайся на вакансии, где отклик уже есть, и не публикуй вакансии, которых нет в triage_packet.json.
```

## Cover-letter human-text check

Step 3 requires the local skill `covering-letter-human` with the anti-AI-signs checklist. It is versioned in the repository at `.agents/skills/covering-letter-human/SKILL.md` and installed for the scheduler session in `~/.dsh/skills/covering-letter-human/SKILL.md` (linked from `~/.agents/skills/covering-letter-human`). Every letter gets a separate audit-and-rewrite pass against that checklist before it is saved to `letters_batch.json`.
