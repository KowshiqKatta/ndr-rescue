"""Pre-publish safety check: known local secrets and sensitive paths, including history.
Does not print secret values. It is not a complete secret scanner.
Run from the project root before pushing.
"""
import os
import re
import subprocess
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent

def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout

values = dotenv_values(ROOT / ".env")
secret_names = ("TMS_API_KEY", "TMS_CREDENTIAL_SECRET", "OPENAI_API_KEY", "OPS_PASSWORD", "TWILIO_AUTH_TOKEN", "VOICE_TEST_TO", "TWILIO_FROM")
secrets = [
    (name, str(values.get(name) or os.environ.get(name) or "").encode())
    for name in secret_names
]
secrets = [(name, value) for name, value in secrets if len(value) >= 8]

def forbidden_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1].lower()
    if any(x.lower() in (".venv", "venv", "data", "logs", "__pycache__") for x in parts[:-1]):
        return True
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if name.endswith((".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm", ".pem", ".key", ".jsonl", ".zip", ".pyc")):
        return True
    return False

issues = set()
def inspect_bytes(blob, source):
    for name, value in secrets:
        if value in blob:
            issues.add((source, f"Contains local {name}"))
    if re.search(rb"sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}", blob):
        issues.add((source, "Looks like an OpenAI key"))

tracked = [x.decode("utf-8","replace") for x in git("ls-files","-z").split(b"\x00") if x]
for rel in tracked:
    if forbidden_path(rel):
        issues.add((rel, "Sensitive or unnecessary tracked path"))
    # Check the index and working copy separately.
    f = ROOT / rel
    if f.is_file() and f.stat().st_size <= 5_000_000:
        inspect_bytes(f.read_bytes(), rel)
    try:
        b = git("show", ":" + rel)
        if len(b) <= 5_000_000:
            inspect_bytes(b, "index:" + rel)
    except subprocess.CalledProcessError:
        pass

# Scan historical blobs and their paths. No remote calls.
seen = set()
try:
    history = git("rev-list", "--objects", "--all").decode("utf-8","replace").splitlines()
except subprocess.CalledProcessError:
    history = []
for line in history:
    oid, _, path = line.partition(" ")
    if not path or oid in seen:
        continue
    seen.add(oid)
    if forbidden_path(path):
        issues.add(("history:" + path, "Sensitive or unnecessary historical path"))
    try:
        if git("cat-file", "-t", oid).strip() != b"blob":
            continue
        if int(git("cat-file", "-s", oid)) <= 5_000_000:
            inspect_bytes(git("cat-file", "-p", oid), "history:" + path)
    except subprocess.CalledProcessError:
        continue

if issues:
    print("STOP: review these findings before publishing. Secret values are omitted.")
    for source, reason in sorted(issues):
        print(f"- {source}: {reason}")
    raise SystemExit(1)
print("PASS: no flagged paths or known local secrets in scanned files/history.")
print("Reviewed tracked paths:", len(tracked), "Historical objects:", len(seen))
print("This is a basic check, not a guarantee that every possible secret is absent.")
