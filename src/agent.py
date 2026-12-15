import os
import json
import requests
from pypdf import PdfReader

class JobAgent:
    def __init__(self, slack_webhook_url=None):
        self.slack_webhook_url = slack_webhook_url or os.getenv("SLACK_WEBHOOK_URL")

    def parse_resume(self, pdf_path: str) -> dict:
        if not os.path.exists(pdf_path):
            raise FileNotFoundError(f"Resume not found at {pdf_path}")
        reader = PdfReader(pdf_path)
        text = ""
        for page in reader.pages:
            text += page.extract_text() or ""
        
        # Simple extraction logic for demonstration
        skills = ["Python", "Architecture", "Management", "Agile", "API"]
        found_skills = [skill for skill in skills if skill.lower() in text.lower()]
        return {"skills": found_skills, "raw_length": len(text)}

    def match_vacancy(self, vacancy: dict, candidate_skills: list) -> bool:
        reqs = vacancy.get("requirements", "").lower()
        matched = any(skill.lower() in reqs for skill in candidate_skills)
        return matched

    def generate_cover_letter(self, vacancy_title: str, candidate_skills: list) -> str:
        skills_str = ", ".join(candidate_skills)
        return f"Dear Hiring Manager,\n\nI am very interested in the {vacancy_title} position. With my extensive background in {skills_str}, I am confident in my ability to deliver exceptional results.\n\nBest regards,\nAnton Ermolenko"

    def send_slack_notification(self, vacancies: list) -> bool:
        if not self.slack_webhook_url:
            return False
        
        blocks = [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Igor found {len(vacancies)} new matching vacancies:*"}},
            {"type": "divider"}
        ]
        for v in vacancies:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"• *{v['title']}* at {v['company']}\n<{v['url']}|View Vacancy>"}
            })
        
        payload = {"username": "Igor", "blocks": blocks}
        response = requests.post(self.slack_webhook_url, json=payload)
        return response.status_code == 200
