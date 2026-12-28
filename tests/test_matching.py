"""Deterministic matching: hard rejects, score breakdown, ranking."""
import pytest

import auto_apply
import matching


@pytest.mark.parametrize("title, reason", [
    ("Менеджер по продажам", "sales_or_bd"),
    ("BDM / Business Development Manager", "sales_or_bd"),
    ("Руководитель PR-проектов", "marketing_or_pr"),
    ("Маркетинг-менеджер", "marketing_or_pr"),
    ("Junior Project Manager", "junior_or_assistant"),
    ("Стажер-аналитик", "junior_or_assistant"),
    ("Помощник руководителя проектов", "junior_or_assistant"),
    ("Руководитель группы разработки", "engineering_ic"),
    ("Руководитель направления архитектуры и разработки", "engineering_ic"),
    ("Руководитель проекта АБС", "missing_experience"),
    ("Руководитель проектов внедрения ERP", "missing_experience"),
    ("Руководитель проектов ITIL", "missing_experience"),
    ("Руководитель проектов Битрикс24", "missing_experience"),
    ("Руководитель направления кредитного риск-менеджмента", "missing_experience"),
    ("Руководитель проекта карточного процессинга", "missing_experience"),
    ("Руководитель направления антифрод", "missing_experience"),
])
def test_hard_rejects_carry_a_reason(title, reason):
    result = matching.evaluate({"title": title})

    assert not result.accepted
    assert reason in result.reasons
    assert reason in result.reason
    assert not matching.prefilter(title)


@pytest.mark.parametrize("title", [
    "Senior Delivery Manager (Центр ИИ)",
    "Руководитель IT проектов — Лента",
    "Delivery Lead — Сбер",
    "Руководитель проектного офиса / Lead Project Manager",
    "Руководитель отдела разработки / PTL",
    "Руководитель направления разработки (Technical Delivery Manager)",
    "Руководитель направления CRM",
    "IT-директор / технический руководитель продукта",
])
def test_delivery_roles_are_accepted(title):
    result = matching.evaluate({"title": title})

    assert result.accepted, result.reason
    assert result.reasons == ()
    assert result.reason == "ok"


def test_missing_experience_in_description_rejects():
    result = matching.evaluate({
        "title": "Senior Delivery Manager",
        "description": "Обязателен опыт работы с АБС-платформой банка.",
    })

    assert not result.accepted
    assert "missing_experience" in result.reasons


def test_engineering_title_without_delivery_role_is_rejected():
    result = matching.evaluate({"title": "Руководитель группы разработки Go"})

    assert not result.accepted
    assert "engineering_ic" in result.reasons


def test_direction_head_outside_target_domain_is_rejected():
    result = matching.evaluate({"title": "Руководитель направления по настройкам автозаказа"})

    assert not result.accepted
    assert "role_level" in result.reasons


def test_breakdown_has_six_components_and_sums_to_score():
    job = {
        "title": "Delivery Manager",
        "description": "FinTech, CRM migration, DWH, agile, remote, PMP",
        "requirements": "kubernetes",
    }
    result = matching.evaluate(job)

    assert set(result.breakdown) == {"role", "domain", "skills", "seniority",
                                     "format", "language"}
    assert result.breakdown["role"] == 3
    assert result.breakdown["domain"] >= 1
    assert result.breakdown["format"] == 1
    assert result.score == sum(result.breakdown.values())


@pytest.mark.parametrize("title", [
    "Internal Project Manager",
    "Enterprise Project Manager",
    "Salesforce Delivery Manager",
    "Руководитель проектов (Абсолют)",
    "Руководитель проектов интернет-магазина",
])
def test_short_title_tokens_need_word_boundaries(title):
    result = matching.evaluate({"title": title})

    assert result.accepted, result.reason


def test_description_rejects_required_german_level():
    result = matching.evaluate({
        "title": "Delivery Manager",
        "description": "ИТ-проекты, CRM. Требование: немецкий язык — C1.",
    })

    assert not result.accepted
    assert "language" in result.reasons


def test_description_german_as_advantage_only_penalizes_language():
    result = matching.evaluate({
        "title": "Delivery Manager",
        "description": "ИТ-проекты, CRM. Немецкий язык будет преимуществом.",
    })

    assert result.accepted, result.reason
    assert result.breakdown["language"] == 0


def test_benefit_junior_mention_does_not_reject_delivery_role():
    result = matching.evaluate({
        "title": "Delivery Manager",
        "description": (
            "ИТ-проекты, CRM. Программа адаптации и помощь руководителя на старте "
            "(для junior позиций)."
        ),
    })

    assert result.accepted, result.reason


def test_generic_marketing_sales_and_erp_mentions_do_not_reject():
    result = matching.evaluate({
        "title": "Руководитель проектов",
        "description": (
            "ИТ-проекты: внедрение систем (ERP, CRM, DWH). "
            "Взаимодействие с отделом маркетинга и отделом продаж."
        ),
    })

    assert result.accepted, result.reason


def test_evaluate_survives_missing_optional_fields():
    assert matching.evaluate({"title": "Delivery Manager"}).accepted
    assert not matching.evaluate({}).accepted


def test_rank_orders_by_score_and_truncates_without_mutating():
    jobs = [
        {"title": "Руководитель проекта", "score": 4},
        {"title": "Delivery Manager", "score": 9},
        {"title": "Delivery Lead", "score": 7},
    ]
    original = list(jobs)

    ranked = matching.rank(jobs, limit=2)

    assert [j["score"] for j in ranked] == [9, 7]
    assert jobs == original


def test_auto_apply_wrappers_delegate_to_matching():
    job = {"title": "Delivery Manager", "description": "FinTech, agile"}

    assert auto_apply.prefilter("Delivery Manager") == matching.prefilter("Delivery Manager")
    assert auto_apply.prefilter("Руководитель группы разработки") is False
    assert auto_apply.score(job) == matching.score(job)


@pytest.mark.parametrize("description, reason", [
    ("Мы ищем менеджера по продажам (проектные продажи), доход: оклад + % от продаж.",
     "sales_or_bd"),
    ("Задачи: разработка CRM-коммуникаций, CRM-маркетинг, email-маркетинг.",
     "marketing_or_pr"),
    ("Ведение проектов по реставрации и капитальному строительству гостиничных комплексов.",
     "non_it_domain"),
    ("Производство межвагонных переходов, внедрение в серийное производство.",
     "non_it_domain"),
    ("Обязанности: планировать сроки, бюджет и отчётность. Опыт управления проектами.",
     "non_it_domain"),
    ("Требуется опыт запуска Forex/CFD-брокера с нуля, знание MT4/MT5.",
     "missing_experience"),
    ("Обязателен опыт работы с карточным процессингом и АБС-платформой банка.",
     "missing_experience"),
    ("Ищем junior project manager: ИТ-проекты, CRM, поддержка команды.",
     "junior_or_assistant"),
    ("Ищем разработчика Python: ИТ-проекты, CRM, написание кода и code review.",
     "engineering_ic"),
    ("Ищем PR-менеджера: ИТ-компания, CRM-платформа, продвижение продукта.",
     "marketing_or_pr"),
])
def test_description_rejects_wrong_role_domain_or_format(description, reason):
    result = matching.evaluate({"title": "Руководитель проектов", "description": description})

    assert not result.accepted
    assert reason in result.reasons


@pytest.mark.parametrize("description", [
    "ИТ-проекты, CRM. Нахождение в Узбекистане обязательно, удалённо.",
    "ИТ-проекты, CRM. Работа без удалёнки, только в офисе.",
])
def test_location_and_work_format_do_not_reject(description):
    result = matching.evaluate({
        "title": "Руководитель проектов",
        "description": description,
    })

    assert result.accepted, result.reason


def test_description_alternative_banking_platforms_do_not_reject():
    result = matching.evaluate({
        "title": "Старший руководитель проектов — Банк. IT",
        "description": (
            "Опыт управления проектами внедрения крупных ИТ платформ в Банке "
            "(АБС, Карточный процессинг, CRM, DWH) от 3 лет. "
            "Наши пожелания к кандидату: PMBOK, Agile, удалённо."
        ),
    })

    assert result.accepted, result.reason
    assert {"role", "domain", "skills", "seniority", "format", "language"} == set(
        result.breakdown)
    assert result.breakdown["format"] == 1


def test_description_domain_score_ranks_target_domains_above_generic_it():
    fintech = {
        "title": "Руководитель проектов",
        "description": "Финтех-платформа: CRM, DWH, AI/ML, e-commerce, Agile, PMP, remote.",
    }
    generic = {
        "title": "Руководитель проектов",
        "description": "ИТ-проекты, согласование сроков и отчётность, гибрид.",
    }

    target_result = matching.evaluate(fintech)
    generic_result = matching.evaluate(generic)

    assert target_result.accepted and generic_result.accepted
    assert target_result.breakdown["domain"] == 3
    assert target_result.breakdown["domain"] > generic_result.breakdown["domain"]
    assert matching.rank([dict(generic), dict(fintech)])[0]["title"] == fintech["title"]


def test_short_latin_domain_tokens_need_word_boundaries():
    result = matching.evaluate({
        "title": "Руководитель проектов",
        "description": "Платформа для email-рассылок и mobile-приложений, планирование сроков.",
    })

    assert not result.accepted
    assert "non_it_domain" in result.reasons


def test_key_skills_list_is_included_in_domain_scoring():
    result = matching.evaluate({
        "title": "Delivery Manager",
        "key_skills": ["CRM", "DWH"],
        "description": "Управление сроками и рисками, гибридный формат.",
    })

    assert result.accepted
    assert result.breakdown["domain"] >= 2
