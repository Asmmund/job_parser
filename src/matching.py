"""Deterministic vacancy matching: hard rejects, score breakdown, ranking.

The rules mirror SCHEDULED_TASK.md. Every rejection carries a machine-readable
reason so a run can show why a vacancy never reached the agent. Matching runs
before any LLM work; a rejected vacancy costs no tokens.
"""
import re
from dataclasses import dataclass, field
from typing import TypedDict


class Vacancy(TypedDict, total=False):
    url: str
    title: str
    company: str
    description: str
    requirements: str
    key_skills: list[str]
    salary: str
    origin: str
    score: int


@dataclass(frozen=True)
class MatchResult:
    accepted: bool
    reasons: tuple[str, ...] = ()
    breakdown: dict[str, int] = field(default_factory=dict)

    @property
    def score(self) -> int:
        return sum(self.breakdown.values())

    @property
    def reason(self) -> str:
        return "ok" if self.accepted else ", ".join(self.reasons)

    def as_dict(self) -> dict:
        return {
            "accepted": self.accepted,
            "reason": self.reason,
            "reasons": list(self.reasons),
            "breakdown": self.breakdown,
            "score": self.score,
        }


# (reason, substrings). Stems on purpose: "разработк" covers разработка/разработки.
TITLE_RULES = (
    ("junior_or_assistant", (
        "стажер", "стажёр", "ассистент", "помощник",
        "начальник участка", "прораб", "куратор",
    )),
    ("sales_or_bd", (
        "продаж", "business development", "пресейл",
        "развитию корпоративного бизнеса", "привлечени", "вовлечени",
        "работе с агентами", "работе с банками", "клиентского опыта", "клиентов",
    )),
    ("marketing_or_pr", (
        "маркет", "marketing", "smm", "pr-", "pr проектов", " pr ", "ивент",
        "медиа", "коммуникац", "бренд", "мероприят", "форум",
    )),
    ("non_it_domain", (
        "строительств", "девелоперск", "девелопмент", "монтаж", "энергет",
        "энерго", "производств", "банкет", "ветеринар", "катализатор", "fit-out",
        "жилое", "электро", "мебел", "рекламное оборудование", "проектировани",
        "геосервис", "экологическ",
    )),
    ("missing_experience", (
        "карточн", "процессинг", "битрикс",
        "антифрод", "кредитн", "риск-менеджмент", "рисков", "комплаенс",
        "защите персональных данных", "информационн", "кибербезопасн", "уязвимост",
        "аудит", "бюджетировани", "ценообразовани", "оплаты труда",
        "онбординг", "платежных систем", "займы", "планово-экономическ",
    )),
    ("work_format", (
        "без удаленки", "только офис", "офисный формат", "без возможности удаленной",
    )),
)

# Short tokens need boundaries so "intern" does not reject "Internal", "sales"
# does not reject "Salesforce", and "erp" does not reject "Enterprise".
TITLE_PATTERNS = (
    ("junior_or_assistant", (
        r"(?<![a-z])junior(?:s)?(?![a-z])",
        r"(?<![a-z])intern(?:s|ship)?(?![a-z])",
        r"(?<![a-z])trainee(?:s|ship)?(?![a-z])",
        r"(?<![а-яёa-z])интерн(?:а|у|ом|ы|ов|ам)?(?![а-яёa-z])",
    )),
    ("sales_or_bd", (
        r"(?<![a-z])sales(?![a-z])",
        r"(?<![a-z])bdm(?![a-z])",
        r"(?<![a-z])pre-?sales?(?![a-z])",
    )),
    ("marketing_or_pr", (
        r"(?<![а-яёa-z])pr(?![а-яёa-z])",
    )),
    ("non_it_domain", (
        r"(?<![а-яёa-z])смр(?![а-яёa-z])",
    )),
    ("missing_experience", (
        r"(?<![а-яёa-z])абс(?![а-яёa-z])",
        r"(?<![a-z])erp(?![a-z])",
        r"(?<![a-z])itil(?![a-z])",
        r"(?<![a-z])bitrix(?![a-z])",
        r"(?<![a-z])kyc(?![a-z])",
        r"(?<![a-z])c&b(?![a-z])",
        r"(?<![a-z])cybersecurity(?![a-z])",
    )),
)

# Multi-word phrases only: a bare "абс" or "erp" would match unrelated words.
TEXT_RULES = (
    ("missing_experience", (
        "кредитный риск", "кредитного риска", "антифрод", "битрикс24", "bitrix24",
        "itil", "erp-систем", "erp систем", "1с:erp", "абс-платформ", "абс платформ",
    )),
    ("language", ("немецкий c1", "немецкий c2", "немецкий b2", "german c1", "german b2")),
)

# Full descriptions only: search snippets (requirements) are too short for these.
DESCRIPTION_RULES = (
    ("junior_or_assistant", (
        "ищем ассистента", "ищем администратора-ассистента", "администратор проектов",
        "координатор проектов", "ассистент руководителя", "помощник руководителя",
        "без опыта работы", "только junior", "junior-позиции", "стажер", "стажёр",
    )),
    ("sales_or_bd", (
        "менеджер по продажам", "менеджера по продажам", "менеджером по продажам",
        "проектные продажи", "активные продажи", "опыт продаж", "опыт проектных продаж",
        "% от продаж", "процент от продаж", "продажа услуг", "продажи товаров",
        "продаж продукции", "холодные звонки", "sales manager", "account executive",
        "b2b sales", "business development manager",
    )),
    ("marketing_or_pr", (
        "crm-маркетинг", "crm-коммуникац", "email-маркетинг", "emarketing",
        "маркетинговая стратегия", "маркетинговых коммуникац", "интернет-маркетинг",
        "digital-маркетинг", "smm-", "pr-проект", "pr-менеджер", "pr менеджер",
        "маркетинг-менеджер", "связи с общественностью", "пресс-служба",
        "бренд-менеджер",
    )),
    ("non_it_domain", (
        "строительн", "девелоп", "градостроительн", "реставрац",
        "капитальному строительству", "капитального строительства", "генподряд",
        "авторский надзор", "архитектурных проектов", "дизайн и архитектурн",
        "парковой мебели", "благоустройств", "вагонов метро", "межвагонн",
        "локомотив", "электропоезд", "рельсовых автобус", "трамва",
        "серийное производство", "химическ", "минеральных удобрен", "карбамид",
        "судостро", "корабл", "градостроительств", "геодез", "картограф", "кадастр",
    )),
    ("work_format", (
        "нахождение в узбекистане обязательно", "обязательное нахождение в",
        "обязательное проживание", "только для резидентов", "без возможности удаленной",
        "только офисный формат", "обязательное посещение офиса",
    )),
    ("missing_experience", (
        "forex/cfd", "форекс", "mt4", "mt5", "ctrader", "поставщики ликвидности",
        "платформе 1с", "1с:предприятие", "1с:интеграция", "1с:erp", "1с erp",
        "1с-платформ", "erp-систем", "erp систем", "itil", "битрикс24",
        "bitrix24", "битрикс", "абс-платформ", "абс платформ", "антифрод",
        "кредитный риск", "кредитного риска",
    )),
)

# Regex rules for tokens that are too short/ambiguous for substring matching.
DESCRIPTION_PATTERNS = (
    ("junior_or_assistant", (
        r"(?:ищем|требует\w*|нуж\w*|ваканси\w*|позици\w*)\s+"
        r"(?:junior|джун|начинающ\w*)",
    )),
    ("sales_or_bd", (
        r"(?<![a-z])bdm(?![a-z])",
    )),
    ("marketing_or_pr", (
        r"(?:ищем|требует\w*|нуж\w*|ваканси\w*|позици\w*)\s+"
        r"(?:маркетолог\w*|pr\b|pr-менеджер\w*)",
    )),
    ("engineering_ic", (
        r"(?:ищем|требует\w*|нуж\w*|ваканси\w*|позици\w*)\s+"
        r"(?:senior\s+|middle\s+|lead\s+|strong\s+|junior\s+)?"
        r"(?:(?:frontend|backend|fullstack|full-stack|python|java|go|golang|php|ruby|"
        r"ios|android|react|node|js|javascript|c\+\+|c#|1с|qa|sre|devops)[\s/-]*)?"
        r"(?:разработчик|developer|программист|тестировщик|qa|sre|devops)",
        r"обязанности[^.]{0,120}(?:писать код|написание кода|code review|"
        r"разработка (?:кода|функционала|микросервис|алгоритмов))",
    )),
    ("missing_experience", (
        r"(?<![a-zа-яё0-9])1с(?![a-zа-яё0-9])",
        r"(?:обязател|требует|необходим|нужен опыт)[^.]{0,120}"
        r"(?:карточн\w*\s+(?:процессинг|продукт)|абс|erp|1с|itil|битрикс|антифрод|"
        r"кредитн\w*\s+риск)",
    )),
    ("non_it_domain", (
        r"(?<![a-z])bim(?![a-z])",
        r"(?<![a-z])cim(?![a-z])",
    )),
    ("language", (
        r"немецк\w*(?:\s+язык)?[\s:—\-()]*(?:c1|c2|b2)(?![a-z0-9])",
        r"(?<![a-z0-9])(?:c1|c2|b2)(?![a-z0-9])[\s:—\-()]*(?:уровень\s+)?немецк",
        r"(?<![a-z0-9])german(?:\s+language)?[\s:—\-()]*(?:c1|c2|b2)(?![a-z0-9])",
        r"(?<![a-z0-9])(?:c1|c2|b2)(?![a-z0-9])[\s:—\-()]*german",
    )),
    ("work_format", (
        r"нахождени\w*\s+в\s+[^.]{1,50}\s+обязательн",
        r"обязательн\w*\s+(?:проживани|нахождени)\w*\s+в",
        r"без\s+удал[её]нки",
        r"без\s+удал[её]нн\w*(?:\s*/\s*гибрид\w*)?(?:\s+формат\w*)?",
        r"без\s+возможности\s+удал[её]нн",
    )),
)

# Target domains from the profile. Latin short tokens need word boundaries:
# naive substring hits like "ai" in "email" or "bi" in "mobile" inflate scores.
DOMAIN_RULES = (
    ("fintech", (
        r"финтех", r"fintech",
        r"(?<![а-яёa-z])банк(?:а|у|ом|е|и|ов|ам|ами|ах)?(?![а-яёa-z])",
        r"банковск",
    )),
    ("crm", (
        r"(?<![a-z])crm(?![a-z])", r"salesforce", r"(?<![a-z])elma(?![a-z])",
        r"amocrm",
    )),
    ("data", (
        r"(?<![a-z])dwh(?![a-z])", r"(?<![a-z])etl(?![a-z])", r"(?<![a-z])bi(?![a-z])",
        r"power\s+bi", r"tableau", r"big\s*data", r"bigdata",
        r"хранилищ\w*\s+данн", r"data[- ]платформ", r"данн\w*[- ]платформ",
        r"управлени\w*\s+данными", r"качеств\w*\s+данных", r"мастер[- ]данн",
        r"витрин\w*\s+данн", r"аналитическ\w*\s+платформ", r"озеро\s+данных",
    )),
    ("ai_ml", (
        r"(?<![a-z])ai(?![a-z])", r"(?<![a-z])ml(?![a-z])",
        r"(?<![а-яёa-z])ии(?![а-яёa-z])", r"искусственн\w*\s+интеллект",
        r"(?<![a-z])llm(?![a-z])", r"машинн\w*\s+обучен", r"нейросет",
        r"(?<![a-z])rag(?![a-z])",
    )),
    ("ecommerce", (
        r"e-?commerce", r"маркетплейс", r"marketplace", r"интернет-торговл",
        r"онлайн-платформ", r"электронн\w*\s+коммерц", r"ритейл",
        r"(?<![a-z])retail(?![a-z])", r"розничн\w*\s+сет",
    )),
    ("it", (
        r"(?<![а-яёa-z])ит(?![а-яёa-z])", r"(?<![а-яёa-z])it(?![а-яёa-z])",
        r"информационн\w*\s+систем", r"информационн\w*\s+технолог",
        r"программн\w*\s+обеспеч", r"разработк\w*\s+по",
        r"(?:внедрени|развити|автоматизаци)\w*\s+[^.]{0,30}"
        r"(?:систем|платформ|сервис|продукт)",
        r"цифров\w*\s+(?:платформ|проект|сервис|продукт|решен)",
        r"автоматизац\w*\s+бизнес-процесс", r"интеграц\w*\s+(?:систем|данных|решени)",
        r"миграц\w*\s+(?:систем|данных|платформ)", r"облачн\w*",
        r"высоконагруженн", r"микросервис", r"(?<![a-z])api(?![a-z])",
        r"devops", r"kubernetes", r"ci/cd", r"(?<![a-z])sql(?![a-z])", r"saas",
        r"видеоаналитик", r"мобильн\w*\s+приложен", r"data[- ]платформ",
        r"highload", r"мобильн\w*\s+разработк", r"тестирован\w*\s+по",
        r"жизненн\w*\s+цикл\w*\s+по", r"(?<![a-z])sdlc(?![a-z])", r"релиз-менедж",
        r"it-платформ", r"ит-платформ", r"технологическ\w*\s+платформ",
        r"платформ\w*\s+автоматизац", r"автоматизац\w*\s+платформ",
    )),
)

ENGINEERING = (
    "разработк", "разработчик", "developer", "backend", "frontend", "devops", "sre",
    "архитектур", "тестировани", "qa", "аналитик", "анализу", "data scientist",
    "инженер", "1с", "golang", "java", "php", "python", "ruby", "android", "ios",
)

# Delivery / PM role names from the profile definition. "руководитель проект"
# covers "руководитель проектов", "руководитель проекта", "проектного офиса".
DELIVERY_ROLE = (
    "delivery", "project manager", "project lead", "program manager",
    "руководитель проект", "руководитель it-проект", "руководитель it проект",
    "it проект", "руководитель цифров",
    "digital-проект", "проектного офиса", "project office", "ptl",
    "технический руководитель", "it-директор", "владелец продукта", "product owner",
)

DIRECTION_HEAD = "руководитель направления"
# Two-letter tokens need word boundaries: "ит" is a substring of many Russian words.
DIRECTION_WORDS = ("crm", "bi", "dwh", "data", "ai", "ml", "ии", "ит", "it",
                   "fintech", "банк")
DIRECTION_STEMS = ("digital", "интеграц", "миграц", "данн")

SKILL_HINTS = (
    "agile", "scrum", "kanban", "pmp", "iso 21502", "uat", "power bi",
    "postgresql", "kubernetes", "stakeholder", "p&l", "t&m",
)

# IT context or a technical delivery domain must be present in a full
# description; fintech/e-commerce alone can be a non-IT business role.
TECH_DOMAIN_CATEGORIES = {"it", "crm", "data", "ai_ml"}


def _hits(text, words):
    return [w for w in words if w in text]


def _as_text(value):
    if isinstance(value, (list, tuple)):
        return " ".join(str(item) for item in value)
    return value if isinstance(value, str) else ""


def _is_engineering(title):
    return bool(_hits(title, ENGINEERING))


def _has_delivery_role(title):
    return bool(_hits(title, DELIVERY_ROLE))


def _direction_head_in_domain(title):
    if DIRECTION_HEAD not in title:
        return False
    words = "|".join(re.escape(w) for w in DIRECTION_WORDS)
    return bool(re.search(rf"(?<![а-яёa-z])({words})(?![а-яёa-z])", title)
                or _hits(title, DIRECTION_STEMS))


def _domain_categories(blob):
    return {
        name for name, patterns in DOMAIN_RULES
        if any(re.search(pattern, blob) for pattern in patterns)
    }


def _breakdown(title, blob, categories):
    role = 3 if _has_delivery_role(title) else 2 if _direction_head_in_domain(title) else 0
    domain = len(categories - {"it"})
    if "it" in categories and domain < 3:
        domain += 1
    return {
        "role": role,
        "domain": min(3, domain),
        "skills": min(2, len(_hits(blob, SKILL_HINTS))),
        "seniority": 2 if _hits(title, ("senior", "старший", "lead", "руководител",
                                        "директор", "head")) else 1 if _hits(
            title, ("manager", "менеджер")) else 0,
        "format": 1 if _hits(blob, ("удален", "удалён", "remote", "гибрид", "hybrid")) else 0,
        "language": 1 if not re.search(r"немецк|german", blob) else 0,
    }


def evaluate(vacancy):
    """Return the match decision for one vacancy; never raises on missing fields."""
    title = _as_text(vacancy.get("title")).lower()
    description = _as_text(vacancy.get("description")).lower()
    requirements = _as_text(vacancy.get("requirements")).lower()
    skills = _as_text(vacancy.get("key_skills")).lower()
    blob = " ".join((title, description, requirements, skills))
    reasons = []
    for reason, words in TITLE_RULES:
        if _hits(title, words):
            reasons.append(reason)
    for reason, patterns in TITLE_PATTERNS:
        if any(re.search(pattern, title) for pattern in patterns) and reason not in reasons:
            reasons.append(reason)
    for reason, words in TEXT_RULES:
        if _hits(blob, words) and reason not in reasons:
            reasons.append(reason)
    for reason, words in DESCRIPTION_RULES:
        if _hits(description, words) and reason not in reasons:
            reasons.append(reason)
    for reason, patterns in DESCRIPTION_PATTERNS:
        if any(re.search(pattern, description) for pattern in patterns) and reason not in reasons:
            reasons.append(reason)
    if _is_engineering(title) and not _has_delivery_role(title):
        reasons.append("engineering_ic")
    if not _has_delivery_role(title) and not _direction_head_in_domain(title):
        reasons.append("role_level")
    categories = _domain_categories(blob)
    if description and not (categories & TECH_DOMAIN_CATEGORIES):
        reasons.append("non_it_domain")
    if reasons:
        return MatchResult(False, tuple(dict.fromkeys(reasons)))
    return MatchResult(True, (), _breakdown(title, blob, categories))


def prefilter(title):
    """Boolean wrapper kept for callers that only have a title."""
    return evaluate({"title": title}).accepted


def score(job):
    return evaluate(job).score


def _rank_score(job):
    # A score already computed by evaluate() is reused; synthetic jobs get one.
    return job["score"] if job.get("score") is not None else score(job)


def rank(jobs, limit=None):
    """Highest score first, then title for a stable order; truncate to `limit`."""
    ordered = sorted(jobs, key=lambda j: (-_rank_score(j), (j.get("title") or "").lower()))
    return ordered[:limit] if limit else ordered
