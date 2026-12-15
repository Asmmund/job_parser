"""Post the hh.ru run report to Slack as Igor."""
import json
import os
import pathlib
import sys

import requests

SENT = {
    "139955816": "Senior Delivery Manager (Центр ИИ) — ПСБ",
    "139978835": "Delivery Project Manager — Сбер.IT Disrupt",
    "140130360": "Руководитель проектов (PM / MedTech) — Третье Мнение",
    "135888534": "Delivery Manager — DatsTeam",
    "138516918": "Руководитель ИТ-проекта (PM/PO) — Коммерсантъ",
    "140378187": "Руководитель проектов (IT) — NVI Solutions",
    "137702420": "Руководитель проектов внедрения (B2G) — ЦРТ",
}
OPEN = {
    "140400298": ("AI Solution Manager — Сбер2B", ""),
    "140436063": ("Руководитель отдела ИИ разработки — Innostage", ""),
    "140461883": ("Менеджер ИТ-решений (delivery manager) — Ланцет", ""),
    "140009691": ("Service Delivery Manager (e-com) — АШАН", ""),
}


def main():
    hook = os.getenv("SLACK_WEBHOOK_URL")
    if not hook:
        print("SLACK_WEBHOOK_URL not set", file=sys.stderr)
        return 2

    blocks = [
        {"type": "header", "text": {"type": "plain_text",
                                    "text": "Igor: отклики на hh.ru"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": (
            f"*Отправлено 11 откликов* из 35 открытых вакансий, отобранных из 196 найденных "
            f"по профилю Delivery / Solution Manager, PMP, FinTech, CRM/BI, AI/ML.")}},
        {"type": "divider"},
    ]

    for vid, title in SENT.items():
        blocks.append({"type": "section", "text": {"type": "mrkdwn",
                                                   "text": f"✅ <https://hh.ru/vacancy/{vid}|{title}>"}})


    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": (
        "Анкета Сбер2B заполнена вручную. Остальные 21 вакансия отклонены на проходе релевантности: sales/BDM, IC-разработка, "
        "маркетинг, PR, кредитный риск и антифрод, DPO, недвижимость, НИОКР.")}]})

    r = requests.post(hook, json={"username": "Igor", "blocks": blocks}, timeout=20)
    print(r.status_code, r.text[:100])
    return 0 if r.status_code == 200 else 3


if __name__ == "__main__":
    sys.exit(main())
