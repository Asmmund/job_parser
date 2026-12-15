"""Post the final Igor report to Slack: vacancies, links, application status."""
import json
import os
import sys

import requests

STATUS_RU = {
    "sent": "отклик отправлен",
    "already": "отклик уже был отправлен ранее",
    "skipped": "не отправляли",
}

STATE = {
    "139955816": ("sent", "Senior Delivery Manager (Центр ИИ)", "ПСБ"),
    "138429812": ("already", "AI/ML Delivery Manager (FinTech)", "Финфрейм"),
    "140068405": ("already", "Руководитель проектов / Technical Delivery Manager", "Right Line"),
    "140276032": ("already", "Руководитель направления разработки (Technical Delivery Manager)", "АЭРО"),
    "140091221": ("skipped", "Delivery manager", "USETECH"),
    "139955816b": ("skip", "", ""),
}


def build_blocks():
    jobs = json.load(open("jobs_detail.json"))
    by_id = {j["url"].rstrip("/").split("/")[-1]: j for j in jobs}

    blocks = [{
        "type": "header",
        "text": {"type": "plain_text", "text": "Igor: новые вакансии и отклики"},
    }, {
        "type": "section",
        "text": {"type": "mrkdwn",
                 "text": (f"*10 вакансий отобраны* из 170 найденных на hh.ru "
                          f"по профилю: Delivery / Solution Manager, PMP, FinTech, CRM/BI, AI/ML.\n"
                          f"*Отклики:* 1 отправлен сейчас, 3 уже были отправлены ранее, 1 пропущен.")},
    }, {"type": "divider"}]

    for vid, (status, title, company) in STATE.items():
        if status == "skip":
            continue
        job = by_id.get(vid, {})
        url = job.get("url") or f"https://hh.ru/vacancy/{vid}"
        salary = job.get("salary") or "зарплата не указана"
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn",
                     "text": f"<{url}|*{title}*>\n{company} · {salary}\n{STATUS_RU[status]}"},
        })

    blocks.append({"type": "context", "elements": [
        {"type": "mrkdwn",
         "text": "USETECH не отправлен: вакансия требует постоянного нахождения в Узбекистане "
                 "и узбекский язык для части коммуникации."}
    ]})
    return blocks


def main():
    hook = os.getenv("SLACK_WEBHOOK_URL")
    if not hook:
        print("SLACK_WEBHOOK_URL is not set", file=sys.stderr)
        return 2
    payload = {"username": "Igor", "blocks": build_blocks()}
    r = requests.post(hook, json=payload, timeout=20)
    print(r.status_code, r.text[:120])
    return 0 if r.status_code == 200 else 3


if __name__ == "__main__":
    sys.exit(main())
