"""CLI for the vacancy pipeline.

Subcommands
  fetch   -> collect + details for unresponded vacancies  => candidates.json
  apply   -> submit letters from a letters JSON           => applied_log.json
  one     -> one vacancy link: vacancy JSON, draft token, confirmed send

Slack reporting lives in post_report.py / reporting.py.
"""
import argparse
import json
import datetime

# Re-exported for tests that patch pathlib.Path read/write seams via this module.
import pathlib  # noqa: F401

def clean_old_logs(log_path, days=5):
    """Удаляет записи из JSON-лога старше указанного количества дней.
    Также сохраняет список удаленных entites в файл .removed_entities.json.
    Поддерживает форматы: applied_log.json (status) и seen_jobs.json (status|timestamp)."""
    log_file = pathlib.Path(log_path)
    removed_file = pathlib.Path(".removed_entities.json")
    
    # Collect existing removed entities if file exists
    existing_removed = []
    if removed_file.exists():
        try:
            existing_removed = json.loads(removed_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeError):
            existing_removed = []

    if not log_file.exists():
        return

    try:
        data = json.loads(log_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeError):
        print(f"[warn] Не удалось прочитать {log_path}, пропускаем очистку")
        return

    cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
    cleaned_data = {}
    removed_entities = []
    
    for key, value in data.items():
        # Обрабатываем формат seen_jobs.json: {"status": "...", "title": "...", "ts": ...}
        if isinstance(value, dict) and "ts" in value:
            try:
                value_ts = datetime.datetime.fromisoformat(value["ts"])
                if value_ts >= cutoff:
                    cleaned_data[key] = value
                else:
                    removed_entities.append({key: value})
                continue
            except ValueError:
                pass
        
        # Обрабатываем формат: "status|timestamp" или просто "status"
        value_str = str(value)
        if "|" in value_str:
            status, timestamp_str = value_str.split("|", 1)
            try:
                timestamp = datetime.datetime.fromisoformat(timestamp_str)
                if timestamp >= cutoff:
                    cleaned_data[key] = value
                else:
                    removed_entities.append({key: value})
                continue
            except ValueError:
                cleaned_data[key] = value
        else:
            # Для applied_log.json без временной метки оставляем все записи
            cleaned_data[key] = value

    log_file.write_text(json.dumps(cleaned_data, ensure_ascii=False), encoding="utf-8")

    # Merge with existing removed entities and save
    all_removed = existing_removed + removed_entities
    removed_file.write_text(json.dumps(all_removed, ensure_ascii=False), encoding="utf-8")