"""Candidate profile extraction and cover-letter generation."""
import os

from pypdf import PdfReader

DEFAULT_RESUME = os.path.expanduser(
    "~/Documents/Ermolenko_Anton_Resume_EN_v2.pdf")
if not os.path.exists(DEFAULT_RESUME):
    # The repo copy keeps runs alive when ~/Documents is not mounted.
    DEFAULT_RESUME = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), os.pardir,
        "Ermolenko_Anton_Resume_EN_v2.pdf")

ROLE_HINT = "Delivery Manager | Solution Manager | PMP"
DOMAINS = "FinTech/banking, CRM (Salesforce, Elma) and BI/DWH migrations, AI/ML delivery"
STRENGTHS = [
    "14 years in IT delivery, including 9 years as a developer (Ruby on Rails, full-stack)",
    "distributed teams up to 30 people, T&M and fixed-price engagements, P&L ownership",
    "Salesforce-to-Elma CRM migration and BI move to a local DWH with no reporting downtime",
    "MDM programme with AI/prompt engineering that cut manual data processing",
    "AI/Data Governance frameworks and security requirements that pass client audits",
]


class Profile:
    def __init__(self, name, headline, years, domains, strengths, raw_text):
        self.name = name
        self.headline = headline
        self.years = years
        self.domains = domains
        self.strengths = strengths
        self.raw_text = raw_text

    def skills(self):
        text = self.raw_text.lower()
        known = ["agile", "scrum", "kanban", "crm", "bi", "dwh", "etl", "ai",
                 "ml", "prompt engineering", "salesforce", "elma", "ruby",
                 "pmp", "iso 21502", "risk management", "uat", "fintech",
                 "power bi", "postgresql", "kubernetes", "stakeholder"]
        found = [k for k in known if k in text]
        return [k.title() if len(k) > 3 else k.upper() for k in found]


def load_profile(pdf_path=DEFAULT_RESUME):
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(pdf_path)
    reader = PdfReader(pdf_path)
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    name = "Anton Ermolenko"
    headline = ROLE_HINT
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Delivery Manager"):
            headline = line[:120]
            break
    return Profile(name, headline, 14, DOMAINS, STRENGTHS, text)


def cover_letter(vacancy, profile):
    """Short, specific letter: role, three relevant facts, closing."""
    title = vacancy.get("title", "the role")
    company = vacancy.get("company") or "your team"
    snippet = (vacancy.get("requirements") or "").lower()

    # Russian stems below match Russian vacancy text; the letter language follows
    # the vacancy language.
    chosen = []
    if any(k in snippet for k in ("crm", "salesforce", "elma", "миграц")):
        chosen.append(profile.strengths[2])
    if any(k in snippet for k in ("bi", "dwh", "etl", "данн", "data")):
        chosen.append(profile.strengths[2] if profile.strengths[2] not in chosen else profile.strengths[3])
    if any(k in snippet for k in ("ai", "ml", "ии", "нейросет")):
        chosen.append(profile.strengths[3])
    if any(k in snippet for k in ("agile", "scrum", "команд", "team")):
        chosen.append(profile.strengths[1])
    for s in profile.strengths:
        if len(chosen) >= 3:
            break
        if s not in chosen:
            chosen.append(s)

    bullets = "\n".join(f"- {s};" for s in chosen[:3])
    return (
        f"Hello,\n\n"
        f"I am applying for {title} at {company}.\n\n"
        f"I am a delivery manager (PMP) with 14 years in IT, and my recent work maps "
        f"directly onto what this role needs:\n\n"
        f"{bullets}\n\n"
        f"Concretely: I ran a Salesforce-to-Elma CRM migration and a BI move to a local "
        f"DWH for J&J Vision Russia with no reporting downtime, and I own scope, budget, "
        f"risk and UAT end to end. Distributed teams up to 30 people, T&M and fixed price.\n\n"
        f"I would be glad to walk through the delivery approach and the numbers in a call.\n\n"
        f"Best regards,\n"
        f"{profile.name}\n"
        f"antony.ermolenko@gmail.com | +7 978 831 07 99 | Telegram @asmmund"
    )
