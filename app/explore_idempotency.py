import uuid
import httpx

from app.tms.client import TMSClient

processed_keys = set()
received_keys = []


def mock_tms(request):

    key = request.headers.get("Idempotency-Key")
    received_keys.append(key)

    if key not in processed_keys:
        processed_keys.add(key)

        print("TMS: Re-attempt scheduled successfully.")
        print("TMS: Simulating lost response.")

        raise httpx.ReadTimeout(
            "Response lost",
            request=request
        )

    print("TMS: Duplicate action prevented.")

    return httpx.Response(
        200,
        json={"status": "scheduled"}
    )


tms = TMSClient(
    base_url="https://mock-tms.example",
    api_key="test-key"
)

# Replace the real HTTP client with a simulated one.
tms.client.close()

tms.client = httpx.Client(
    base_url="https://mock-tms.example",
    transport=httpx.MockTransport(mock_tms)
)

try:
    action_id = str(uuid.uuid4())

    result = tms.schedule_reattempt(
        awb="TEST-AWB-001",
        date="2026-12-23",
        slot="morning",
        idempotency_key=action_id
    )

    print("Final result:", result)
    print("HTTP requests:", len(received_keys))
    print("Unique actions:", len(processed_keys))

    assert len(received_keys) == 2
    assert received_keys[0] == received_keys[1]
    assert len(processed_keys) == 1

    print("Idempotency test passed!")

finally:
    tms.close()