"""Pin direct runtime packages to versions installed in your working venv."""
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path

PACKAGES = ("fastapi", "uvicorn", "httpx", "pydantic", "python-dotenv", "cryptography", "openai")
missing = []
pins = []
for name in PACKAGES:
    try:
        pins.append(f"{name}=={version(name)}")
    except PackageNotFoundError:
        missing.append(name)
if missing:
    raise SystemExit("Missing packages: " + ", ".join(missing) + ". Activate the working virtual environment.")
path = Path(__file__).resolve().parent.parent / "requirements-deploy.txt"
path.write_text("\n".join(pins) + "\n", encoding="utf-8")
print(f"Created {path.name} with {len(pins)} direct dependencies.")
