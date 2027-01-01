"""The scheduled entry point runs fetch, apply and report for all sources."""
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _fake_python(bin_dir, log_path, failing=None):
    fake = bin_dir / "python3"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "argv = sys.argv[1:]\n"
        "with open(os.environ['CALL_LOG'], 'a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps({'argv': argv,\n"
        "        'pythonpath': os.environ.get('PYTHONPATH', '')}) + '\\n')\n"
        f"if {failing!r} and {failing!r} in argv:\n"
        "    sys.exit(1)\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)


def _run_script(tmp_path, failing=None):
    script = tmp_path / "schedule_run.sh"
    script.write_text((ROOT / "schedule_run.sh").read_text(encoding="utf-8"), encoding="utf-8")
    script.chmod(0o755)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log_path = tmp_path / "calls.jsonl"
    _fake_python(bin_dir, log_path, failing=failing)
    (tmp_path / "letters_batch.json").write_text('{"letters":[]}', encoding="utf-8")
    env = {**os.environ,
           "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
           "CALL_LOG": str(log_path),
           "PYTHON": "python3"}
    env.pop("JOB_PARSER_DAYS", None)
    proc = subprocess.run(["bash", str(script)], env=env,
                          capture_output=True, text=True)
    calls = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    return proc, calls


def test_schedule_run_fetches_all_sources_applies_and_posts_report(tmp_path):
    proc, calls = _run_script(tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert [call["argv"][0] for call in calls] == [
        "auto_apply.py", "auto_apply.py", "post_report.py"]

    fetch = calls[0]["argv"]
    assert fetch[0] == "auto_apply.py" and fetch[1] == "fetch"
    assert "--headless" in fetch
    assert fetch[fetch.index("--days") + 1] == "3"
    assert "--habr" in fetch
    assert fetch[fetch.index("--pages") + 1] == "2"
    assert fetch[fetch.index("--max-details") + 1] == "40"
    assert str(tmp_path / "src") in calls[0]["pythonpath"]
    assert str(tmp_path) in calls[0]["pythonpath"]

    apply = calls[1]["argv"]
    assert apply[0] == "auto_apply.py" and apply[1] == "apply"
    assert apply[apply.index("--letters") + 1] == "letters_batch.json"
    assert "--headless" in apply
    assert "--habr" in apply

    assert calls[2]["argv"] == ["post_report.py"]


def test_schedule_run_honours_days_override(tmp_path):
    script = tmp_path / "schedule_run.sh"
    script.write_text((ROOT / "schedule_run.sh").read_text(encoding="utf-8"), encoding="utf-8")
    script.chmod(0o755)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log_path = tmp_path / "calls.jsonl"
    _fake_python(bin_dir, log_path)
    (tmp_path / "letters_batch.json").write_text('{"letters":[]}', encoding="utf-8")
    env = {**os.environ,
           "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
           "CALL_LOG": str(log_path),
           "PYTHON": "python3",
           "JOB_PARSER_DAYS": "5"}
    proc = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True)
    fetch = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])["argv"]

    assert proc.returncode == 0, proc.stderr
    assert fetch[fetch.index("--days") + 1] == "5"


def test_schedule_run_still_posts_report_when_apply_fails(tmp_path):
    proc, calls = _run_script(tmp_path, failing="apply")

    assert proc.returncode == 1
    assert calls[-1]["argv"] == ["post_report.py"]
