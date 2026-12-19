"""Measure the triage workload proxy and matching quality on local artefacts.

Run from the repo root:
  PYTHONPATH=src:. ./venv/bin/python validation/measure.py
  PYTHONPATH=src:. ./venv/bin/python validation/measure.py --candidates candidates.json
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from matching import evaluate, rank  # noqa: E402

LABELS = ROOT / "validation" / "labels.jsonl"
DESCRIPTIONS = ROOT / "validation" / "descriptions.json"


def load_rows():
    rows = [json.loads(line) for line in LABELS.read_text(encoding="utf-8").splitlines() if line]
    descriptions = json.loads(DESCRIPTIONS.read_text(encoding="utf-8")) if DESCRIPTIONS.exists() else {}
    for row in rows:
        row["description"] = descriptions.get(row["url"], "")
    return rows


def labelled_metrics(rows, with_description=True):
    selected = []
    for row in rows:
        job = {"title": row["title"]}
        if with_description and row.get("description"):
            job["description"] = row["description"]
        if evaluate(job).accepted:
            selected.append(row)
    positives = sum(row["label"] == "acceptable" for row in rows)
    tp = sum(row["label"] == "acceptable" for row in selected)
    return {
        "labelled_total": len(rows),
        "labelled_positives": positives,
        "selected": len(selected),
        "true_positives": tp,
        "precision": round(tp / len(selected), 4) if selected else None,
        "recall": round(tp / positives, 4) if positives else None,
    }


def packet_metrics(path):
    packet = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    return {
        "triage_packet_size": len(packet),
        "triage_packet_chars": sum(len(p.get("description") or "") for p in packet),
        "triage_packet_json_chars": len(json.dumps(packet, ensure_ascii=False)),
    }


def candidates_after(path, limit=25):
    jobs = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    accepted = []
    for job in jobs:
        match = evaluate(job)
        if match.accepted:
            accepted.append({**job, "score": match.score, "match": match.as_dict()})
    kept = rank(accepted, limit)
    return {
        "candidates": len(jobs),
        "candidates_accepted": len(kept),
        "packet_after_size": len(kept),
        "packet_after_chars": sum(len((j.get("description") or "")[:400]) for j in kept),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--packet", default=str(ROOT / "validation/triage_packet.baseline.json"))
    ap.add_argument("--current", default=str(ROOT / "triage_packet.json"))
    ap.add_argument("--candidates", default=str(ROOT / "candidates.json"))
    ap.add_argument("--limit", type=int, default=25)
    args = ap.parse_args()
    before = packet_metrics(args.packet)
    after = packet_metrics(args.current)
    rows = load_rows()
    described = [row for row in rows if row.get("description")]
    out = {
        "before_packet": before,
        "after_packet": after,
        "reduction_pct": {
            "size": round(100 * (1 - after["triage_packet_size"] / before["triage_packet_size"]), 1)
            if before["triage_packet_size"] else None,
            "chars": round(100 * (1 - after["triage_packet_chars"] / before["triage_packet_chars"]), 1)
            if before["triage_packet_chars"] else None,
        },
        "after_candidates": candidates_after(args.candidates, args.limit),
        "labelled": labelled_metrics(rows),
        "labelled_title_only": labelled_metrics(rows, with_description=False),
        "labelled_described": labelled_metrics(described),
        "labelled_described_title_only": labelled_metrics(described, with_description=False),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
