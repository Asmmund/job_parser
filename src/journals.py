"""Application journals shared by batch and one-off sends.

applied_log.json records the outcome per vacancy and blocks every retry;
seen_jobs.json feeds fetch caching. Write applied first: if the second write
fails, the stronger duplicate guard is already on disk.
"""
import json
import pathlib
import time

from json_io import read_json, write_json

APPLIED_LOG = pathlib.Path("applied_log.json")
SEEN_JOBS = pathlib.Path("seen_jobs.json")


def _load_for_send(path, error_status):
    name = pathlib.Path(path).name
    try:
        data = read_json(path, {})
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None, (error_status, f"Не удалось прочитать {name}; действие остановлено.")
    if not isinstance(data, dict):
        return None, (error_status, f"Журнал {name} имеет неверный формат; действие остановлено.")
    return data, None


def check_duplicate(vacancy_id, applied_path=APPLIED_LOG, seen_path=SEEN_JOBS):
    """Return (applied, seen, error); error is None or (status, message)."""
    applied, error = _load_for_send(applied_path, "error:applied_log_unreadable")
    if error:
        return None, None, error
    if vacancy_id in applied:
        return None, None, (
            "duplicate",
            "Отклик для этой вакансии уже есть в applied_log.json; повторно не отправляю.",
        )
    seen, error = _load_for_send(seen_path, "error:seen_jobs_unreadable")
    if error:
        return None, None, error
    if vacancy_id in seen:
        entry = seen[vacancy_id]
        if not isinstance(entry, dict) or not isinstance(entry.get("status"), str):
            return None, None, (
                "error:seen_jobs_unreadable",
                "Запись seen_jobs.json для вакансии повреждена; действие остановлено.",
            )
        if entry["status"] in ("sent", "already"):
            return None, None, (
                "duplicate",
                "Отклик для этой вакансии уже отмечен в seen_jobs.json; повторно не отправляю.",
            )
    return applied, seen, None


def seen_entry(title, status, now=None):
    return {
        "status": "sent" if status == "sent" else "open",
        "title": title,
        "ts": int(time.time() if now is None else now),
    }


def record_attempt(applied, seen, vacancy_id, title, status, now=None):
    applied[vacancy_id] = status
    seen[vacancy_id] = seen_entry(title, status, now)


def persist_attempt(vacancy_id, title, status, applied, seen, now=None):
    record_attempt(applied, seen, vacancy_id, title, status, now)
    write_json(APPLIED_LOG, applied)
    write_json(SEEN_JOBS, seen)


def persist_batch_attempt(vacancy_id, title, status, applied,
                          applied_path=APPLIED_LOG, seen_path=SEEN_JOBS, now=None,
                          seen_status=None):
    """Persist one batch result applied-first, then refresh its seen entry."""
    applied[vacancy_id] = status
    write_json(applied_path, applied)
    seen = read_json(seen_path, {})
    seen[vacancy_id] = seen_entry(title, status if seen_status is None else seen_status, now)
    write_json(seen_path, seen)
