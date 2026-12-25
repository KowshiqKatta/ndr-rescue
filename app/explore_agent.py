import os
import httpx

from dotenv import load_dotenv

load_dotenv()

BASE_URL = "http://127.0.0.1:8000"

awb = input("Fresh test AWB: ").strip()

with httpx.Client(timeout=120.0) as client:

    response = client.post(
        f"{BASE_URL}/api/eval/conversations",
        json={
            "awb": awb,
            "tms_api_key": os.environ["TMS_API_KEY"]
        }
    )

    response.raise_for_status()

    conversation = response.json()

    conversation_id = conversation["conversation_id"]

    print("Agent:", conversation["messages"])

    while True:

        text = input("\nCustomer: ")

        if text.casefold() == "exit":
            break

        response = client.post(
            f"{BASE_URL}/api/eval/conversations/"
            f"{conversation_id}/messages",
            json={"text": text}
        )

        response.raise_for_status()

        print("Agent:", response.json()["messages"])