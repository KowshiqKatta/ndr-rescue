import os
import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "https://ndr-rescue-production-aa087eb4.up.railway.app"

awb = input("Enter fresh test AWB: ").strip()

with httpx.Client(timeout=90.0) as client:

    response = client.post(
        f"{BASE_URL}/api/eval/conversations",
        json={
            "awb": awb,
            "tms_api_key": os.environ["TMS_API_KEY"]
        }
    )

    print("Status code:", response.status_code)
    response.raise_for_status()

    result = response.json()
    conversation_id = result["conversation_id"]

    print("Conversation ID:", conversation_id)
    print("Agent:", result["messages"])

    while True:
        message = input("\nCustomer: ").strip()

        if message.lower() == "exit":
            break

        response = client.post(
            f"{BASE_URL}/api/eval/conversations/{conversation_id}/messages",
            json={"text": message}
        )

        print("Status code:", response.status_code)
        response.raise_for_status()

        print("Agent:", response.json()["messages"])