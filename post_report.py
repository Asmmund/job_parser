"""Post the hh.ru run report to Slack as Igor.

Application ids and statuses below reflect the runs performed on 2025-12-15.
Vacancy titles are kept as published on hh.ru, with an English gloss.
"""
import os
import sys

import requests

SENT = {
    "139955816": "Senior Delivery Manager, AI Center (ПСБ)",
    "139978835": "Delivery Project Manager (Sber.IT Disrupt)",
    "140130360": "Project Manager, MedTech (Third Opinion)",
    "135888534": "Delivery Manager (DatsTeam)",
    "138516918": "IT Project Manager, PM/PO (Kommersant)",
    "140378187": "Project Manager, IT (NVI Solutions)",
    "137702420": "Project Manager, B2G implementation (CRT)",
    "140400298": "AI Solution Manager (Sber2B), questionnaire filled",
    "140436063": "Head of AI Development (Innostage)",
    "140461883": "IT Solutions Manager / delivery manager (Lancet)",
    "140009691": "Service Delivery Manager, e-com (AUCHAN)",
}


def main():
    hook = os.getenv("SLACK_WEBHOOK_URL")
    if not hook:
        print("SLACK_WEBHOOK_URL not set", file=sys.stderr)
        return 2

    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": "Igor: hh.ru applications"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": (
            f"*{len(SENT)} applications submitted* out of 35 open vacancies, selected from "
            f"196 found for the Delivery / Solution Manager, PMP, FinTech, CRM/BI, AI/ML profile.")}},
        {"type": "divider"},
    ]
    for vid, title in SENT.items():
        blocks.append({"type": "section", "text": {
            "type": "mrkdwn", "text": f"✅ <https://hh.ru/vacancy/{vid}|{title}>"}})

    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": (
        "The Sber2B employer questionnaire was answered manually. The other 21 vacancies were "
        "rejected in the relevance pass: sales/BDM, individual-contributor engineering, marketing, "
        "PR, credit risk and anti-fraud, DPO, mortgages, R&D.")}]})

    response = requests.post(hook, json={"username": "Igor", "blocks": blocks}, timeout=20)
    print(response.status_code, response.text[:100])
    return 0 if response.status_code == 200 else 3


if __name__ == "__main__":
    sys.exit(main())
