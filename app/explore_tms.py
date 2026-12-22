import httpx

BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"

response = httpx.get(BASE_URL, timeout=30.0)

print("Status code:", response.status_code)
print("Content type:", response.headers.get("content-type"))
print("Response:", response.text[:1000])