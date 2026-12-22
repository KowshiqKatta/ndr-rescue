import os
import httpx
from dotenv import load_dotenv

load_dotenv()

response = httpx.post(
    f"{os.environ['TMS_BASE_URL']}/v1/sandbox/ndr",
    headers={
        "Authorization": f"Bearer {os.environ['TMS_API_KEY']}"
    },
    json={
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "language": "en",
        "customer_name": "Test Customer"
    },
    timeout=30.0
)

print("Status code:", response.status_code)

response.raise_for_status()

result = response.json()

print("Response fields:", list(result.keys()))

for field in ["awb", "ndr_id"]:
    if field in result:
        print(f"{field}: {result[field]}")

for key, value in result.items():
    if isinstance(value, dict):
        print(f"Nested object: {key}")
        print("Fields:", list(value.keys()))

        for field in ["awb", "ndr_id"]:
            if field in value:
                print(f"{field}: {value[field]}")