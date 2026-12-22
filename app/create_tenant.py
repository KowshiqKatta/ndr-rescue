from pathlib import Path

import httpx

BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"

env_path = Path(__file__).resolve().parents[1] / ".env"

if env_path.exists():
    raise SystemExit(".env already exists. Check it before creating another tenant.")

response = httpx.post(
    f"{BASE_URL}/v1/sandbox/tenants",
    json={"name": "ndr-rescue-kowshiq"},
    timeout=30.0
)

print("Status code:", response.status_code)

response.raise_for_status()

data = response.json()

print("Response fields:", list(data.keys()))

api_key = data.get("api_key") or data.get("key")

if api_key:
    with env_path.open("x", encoding="utf-8") as file:
        file.write(f"TMS_BASE_URL={BASE_URL}\n")
        file.write(f"TMS_API_KEY={api_key}\n")

    print("API key securely saved to local .env file.")
else:
    print("Unexpected response structure. Inspect the field names.")