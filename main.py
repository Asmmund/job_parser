#!/usr/bin/env python3
"""Entry point for the job application agent."""
import os
import sys
from src.agent import JobAgent

def main():
    slack_url = os.getenv("SLACK_WEBHOOK_URL")
    resume_path = os.getenv("RESUME_PATH", "/Users/antonyermolenko/Documents/Ermolenko_Anton_Resume_EN_v2.pdf")
    
    agent = JobAgent(slack_webhook_url=slack_url)
    
    print(f"[*] Parsed resume: {resume_path}")
    profile = agent.parse_resume(resume_path)
    print(f"[*] Skills found: {profile['skills']}")
    
    # Demo vacancy (would be fetched from hh.ru in production)
    demo_vacancies = [
        {"title": "Senior Python Developer", "company": "Demo Corp", "url": "https://example.com/job/1", "requirements": "Python, API, REST"},
        {"title": "Java Engineer", "company": "Demo Corp", "url": "https://example.com/job/2", "requirements": "Java, Spring"},
    ]
    
    matched = [v for v in demo_vacancies if agent.match_vacancy(v, profile["skills"])]
    print(f"[*] Matched vacancies: {len(matched)}")
    
    for v in matched:
        letter = agent.generate_cover_letter(v["title"], profile["skills"])
        print(f"--- Cover letter for {v['title']} ---\n{letter}")
    
    if matched:
        success = agent.send_slack_notification(matched)
        print(f"[*] Slack notification sent: {success}")
    else:
        print("[*] No matched vacancies. Nothing to send.")
    
    return 0

if __name__ == "__main__":
    sys.exit(main())
