"""Cache of triage decisions keyed by vacancy id + profile hash + prompt version.

`auto_apply.py fetch` skips an opened vacancy when the cache still holds a
"rejected" decision for the same profile, prompt and vacancy content, so the
scheduled agent does not read it again in triage_packet.json.

shortcut: content hash covers title + first 400 description chars; the agent
records decisions with `python src/triage_cache.py --reject <id> ...`.
"""
import argparse
import hashlib
import json
import os
import pathlib
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROMPT_FILE = ROOT / "SCHEDULED_TASK.md"
TTL_DAYS = 14
ROLE_HINT = "Delivery Manager | Solution Manager | PMP"
DOMAINS = "FinTech/banking, CRM (Salesforce, Elma) and BI/DWH migrations, AI/ML delivery"
STRENGTHS = [
    "14 years in IT delivery, including 9 years as a developer (Ruby on Rails, full-stack)",
    "distributed teams up to 30 people, T&M and fixed-price engagements, P&L ownership",
    "Salesforce-to-Elma CRM migration and BI move to a local DWH with no reporting downtime",
    "MDM programme with AI/prompt engineering that cut manual data processing",
    "AI/Data Governance frameworks and security requirements that pass client audits",
]


def profile_hash():
    blob = "|".join([ROLE_HINT, DOMAINS, *STRENGTHS])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def prompt_version(path=None):
    return hashlib.sha256(pathlib.Path(path or PROMPT_FILE).read_bytes()).hexdigest()[:16]


def content_hash(job):
    blob = f"{job.get('title', '').strip().lower()}\n{(job.get('description') or '')[:400]}"
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def cache_key(vacancy_id, profile, prompt):
    raw = f"{vacancy_id}|{profile}|{prompt}".encode()
    return hashlib.sha256(raw).hexdigest()[:24]


class TriageCache:
    def __init__(self, path="triage_cache.json", profile=None, prompt=None, now=None):
        self.path = pathlib.Path(path)
        self.profile = profile or profile_hash()
        self.prompt = prompt or prompt_version()
        self.now = now if now is not None else time.time()
        self.entries = self._load()

    def _load(self):
        if not self.path.is_file():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def key(self, vacancy_id):
        return cache_key(vacancy_id, self.profile, self.prompt)

    def prune(self):
        cutoff = self.now - TTL_DAYS * 86400
        self.entries = {k: v for k, v in self.entries.items()
                        if v.get("ts", 0) >= cutoff}

    def get(self, vacancy_id, job=None):
        entry = self.entries.get(self.key(vacancy_id))
        if not entry:
            return None
        if job is not None and entry.get("content_hash") != content_hash(job):
            return None
        return entry.get("decision")

    def put(self, vacancy_id, decision, job=None):
        self.entries[self.key(vacancy_id)] = {
            "decision": decision,
            "content_hash": content_hash(job or {}),
            "ts": int(self.now),
        }
        self.save()

    def save(self):
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.entries, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


def record_rejections(ids, packet_path="triage_packet.json", cache_path="triage_cache.json"):
    packet = json.loads(pathlib.Path(packet_path).read_text(encoding="utf-8"))
    cache = TriageCache(cache_path)
    cache.prune()
    recorded = 0
    for item in packet:
        if str(item.get("id")) in {str(i) for i in ids}:
            cache.put(str(item["id"]), "rejected", item)
            recorded += 1
    return recorded


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record agent triage decisions")
    ap.add_argument("--packet", default="triage_packet.json")
    ap.add_argument("--cache", default="triage_cache.json")
    ap.add_argument("--reject", nargs="+", required=True, help="vacancy ids rejected in triage")
    args = ap.parse_args(argv)
    recorded = record_rejections(args.reject, args.packet, args.cache)
    print(f"recorded {recorded} rejected decisions in {args.cache}")
    return 0 if recorded else 1


if __name__ == "__main__":
    raise SystemExit(main())
