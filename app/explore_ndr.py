import os

import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.getenv("TMS_BASE_URL")
API_KEY = os.getenv("TMS_API_KEY")

if not BASE_URL or not API_KEY:
    raise SystemExit("Missing TMS configuration.")

headers = {
    "Authorization": f"Bearer {API_KEY}"
}

params = {
    "status": "open",
    "page": 1,
    "per_page": 5
}

response = httpx.get(
    f"{BASE_URL}/v1/ndr",
    headers=headers,
    params=params,
    timeout=30.0
)

print("Status code:", response.status_code)

response.raise_for_status()

data = response.json()

print("Response type:", type(data).__name__)

if isinstance(data, dict):
    print("Response fields:", list(data.keys()))

    for key, value in data.items():
        print(key, ":", type(value).__name__)