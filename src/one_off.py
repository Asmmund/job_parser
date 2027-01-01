"""One-vacancy link flow: details, draft validation and confirmed send."""
import contextlib
import sys

import journals
from hh_client import HHCaptchaError, HHClient
from json_io import read_json
from vacancies import canonical_vacancy_url, draft_token

OPERATOR_ACTION = "требует действий оператора"


def _result(status, vacancy_id, message, **extra):
    return {"status": status, "id": vacancy_id, "message": message, **extra}


def exit_code(status):
    if status == "invalid_link":
        return 2
    if status in ("draft_ready", "draft_shown", "sent"):
        return 0
    return 1


def _is_captcha_error(exc):
    if isinstance(exc, HHCaptchaError):
        return True
    return (type(exc).__name__ in ("HHCaptchaError", "HHError")
            and "captcha" in str(exc).lower())


def _read_one_draft(path, canonical_url):
    try:
        data = read_json(path, None)
    except (OSError, UnicodeError, ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    letters = data.get("letters")
    if not isinstance(letters, list) or len(letters) != 1:
        return None
    item = letters[0]
    if not isinstance(item, dict):
        return None
    url, title, text = item.get("url"), item.get("title"), item.get("text")
    if not isinstance(url, str) or url != canonical_url:
        return None
    if not isinstance(title, str) or not isinstance(text, str) or not text.strip():
        return None
    return item


def _persist_attempt(vacancy_id, title, status, applied, seen):
    try:
        journals.persist_attempt(vacancy_id, title, status, applied, seen)
    except Exception as exc:
        return _result(f"error:{type(exc).__name__}", vacancy_id,
                       "Не удалось сохранить журнал отклика; повторная отправка не выполнялась.")
    return None


def _normalize_apply_result(ok, msg):
    msg = str(msg)
    if ok:
        if msg == "sent":
            return "sent", "Отклик отправлен; hh.ru подтвердил отправку."
        return "unknown:" + msg[:100], "hh.ru не подтвердил отправку; статус sent не записан."
    if msg == "no_letter_field":
        return "blocked:employer_questionnaire", (
            f"Вакансия {OPERATOR_ACTION}: заполните анкету работодателя или поле письма вручную.")
    if msg in ("blocked:employer_questionnaire", "blocked:captcha"):
        if msg == "blocked:captcha":
            return msg, f"hh.ru {OPERATOR_ACTION}: решите капчу в видимом окне и повторите запуск."
        return msg, f"Вакансия {OPERATOR_ACTION}: заполните анкету работодателя вручную."
    if msg == "already_responded":
        return msg, "hh.ru показывает, что отклик на эту вакансию уже оставлен."
    if msg in ("no_button", "no_submit"):
        return msg, "Не найдена кнопка отклика или отправки; отклик не отправлен."
    if msg.startswith("unknown:"):
        return msg, f"hh.ru не подтвердил отправку; статус sent не записан ({msg})."
    if msg.startswith("error:"):
        return msg, "Ошибка во время отклика; отправка не подтверждена."
    return "unknown:" + msg[:100], f"hh.ru не подтвердил отправку; статус sent не записан ({msg})."


def _fetch_one(args, canonical_url, vacancy_id, client_cls=HHClient):
    try:
        with contextlib.redirect_stdout(sys.stderr):
            with client_cls(headless=getattr(args, "headless", False),
                            profile_dir="./.hh_profile") as client:
                method = getattr(client, "one_details", None)
                details = method(canonical_url) if callable(method) else client.details(canonical_url)
    except Exception as exc:
        if _is_captcha_error(exc):
            return _result("blocked:captcha", vacancy_id,
                           f"hh.ru {OPERATOR_ACTION}: решите капчу в видимом окне и повторите запуск.")
        return _result(f"error:{type(exc).__name__}", vacancy_id,
                       "Не удалось открыть или разобрать вакансию.")
    if details.get("already_responded"):
        return _result("already_responded", vacancy_id,
                       "hh.ru показывает, что отклик на эту вакансию уже оставлен.")
    vacancy = {
        "id": vacancy_id,
        "url": canonical_url,
        "title": details.get("title") or "",
        "company": details.get("company") or "",
        "salary": details.get("salary") or "",
        "description": details.get("description") or "",
        "key_skills": list(details.get("key_skills") or []),
        "already_responded": False,
    }
    return _result("draft_ready", vacancy_id,
                   "Вакансия открыта; подготовьте черновик письма по правилам скилла.",
                   vacancy=vacancy)


def _send_one(args, canonical_url, vacancy_id, title, text, applied, seen, client_cls=HHClient):
    status = message = None
    persist_error = None
    attempt_started = False
    try:
        with contextlib.redirect_stdout(sys.stderr):
            with client_cls(headless=getattr(args, "headless", False),
                            profile_dir="./.hh_profile") as client:
                attempt_started = True
                try:
                    method = getattr(client, "one_apply", None)
                    if callable(method):
                        ok, msg = method(canonical_url, text)
                    else:
                        ok, msg = client.apply(canonical_url, text)
                except Exception as exc:
                    if _is_captcha_error(exc):
                        status = "blocked:captcha"
                        message = (f"hh.ru {OPERATOR_ACTION}: решите капчу в видимом окне "
                                   "и повторите запуск.")
                    else:
                        status = f"error:{type(exc).__name__}"
                        message = "Ошибка во время отклика; отправка не подтверждена."
                else:
                    status, message = _normalize_apply_result(ok, msg)
                # Persist inside the client context so journals land before teardown.
                persist_error = _persist_attempt(vacancy_id, title, status, applied, seen)
    except Exception as exc:
        if not attempt_started:
            return _result(f"error:{type(exc).__name__}", vacancy_id,
                           "Не удалось запустить браузер; отклик не отправлялся.")
        if status is None:
            status = f"error:{type(exc).__name__}"
            message = "Ошибка во время отклика; отправка не подтверждена."
    if persist_error:
        return persist_error
    return _result(status, vacancy_id, message)


def run_one(args, client_cls=HHClient):
    import datetime
    import json
    import pathlib

    def clean_old_logs(log_path, days=5):
        """Удаляет записи из JSON-лога старше указанного количества дней."""
        log_file = pathlib.Path(log_path)
        if not log_file.exists():
            return

        try:
            data = json.loads(log_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeError):
            print(f"[warn] Не удалось прочитать {log_path}, пропускаем очистку", file=sys.stderr)
            return

        if not isinstance(data, dict):
            print(f"[warn] Неверный формат {log_path}, пропускаем очистку", file=sys.stderr)
            return

        cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
        cleaned_data = {}
        for key, value in data.items():
            if isinstance(value, str) and "|" in value:
                status, timestamp_str = value.split("|", 1)
                try:
                    timestamp = datetime.datetime.fromisoformat(timestamp_str)
                    if timestamp >= cutoff:
                        cleaned_data[key] = value
                except ValueError:
                    cleaned_data[key] = value  # Если не удалось распарсить дату, оставляем запись
            else:
                cleaned_data[key] = value
        log_file.write_text(json.dumps(cleaned_data, ensure_ascii=False), encoding="utf-8")

    clean_old_logs("applied_log.json", days=5)
    clean_old_logs("seen_jobs.json", days=5)
    canonical_url = canonical_vacancy_url(getattr(args, "url", ""))
    if canonical_url is None:
        return _result(
            "invalid_link", None,
            "Нужна ссылка на вакансию hh.ru или zarplata.ru вида https://hh.ru/vacancy/<id>.")
    vacancy_id = canonical_url.rsplit("/", 1)[-1]
    applied, seen, error = journals.check_duplicate(vacancy_id)
    if error:
        return _result(error[0], vacancy_id, error[1])

    draft_path = getattr(args, "draft", None)
    send = bool(getattr(args, "send", False))
    confirm = getattr(args, "confirm", None)
    if send and (draft_path is None or confirm is None):
        return _result("error:confirmation_required", vacancy_id,
                       "Для отправки нужны --draft и --confirm с токеном показанного черновика.")
    if not send and confirm is not None:
        return _result("error:confirmation_required", vacancy_id,
                       "--confirm используется только вместе с --send.")
    if draft_path is None:
        return _fetch_one(args, canonical_url, vacancy_id, client_cls=client_cls)

    item = _read_one_draft(draft_path, canonical_url)
    if item is None:
        return _result("error:invalid_draft", vacancy_id,
                       "Черновик должен быть JSON с ровно одним письмом для этой вакансии.")
    text, title = item["text"], item["title"]
    token = draft_token(canonical_url, text)
    if not send:
        return _result("draft_shown", vacancy_id,
                       "Черновик показан; отправка не выполнялась.",
                       draft_text=text, draft_token=token)
    if confirm != token:
        return _result("error:confirmation_mismatch", vacancy_id,
                       "Токен подтверждения не совпадает с показанным черновиком.")
    applied, seen, error = journals.check_duplicate(vacancy_id)
    if error:
        return _result(error[0], vacancy_id, error[1])
    return _send_one(args, canonical_url, vacancy_id, title, text, applied, seen,
                     client_cls=client_cls)
