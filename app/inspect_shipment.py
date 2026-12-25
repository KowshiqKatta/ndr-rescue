import os

from dotenv import load_dotenv

load_dotenv()

from app.tms.client import TMSClient

tms = TMSClient(
    base_url=os.environ["TMS_BASE_URL"],
    api_key=os.environ["TMS_API_KEY"]
)

try:
    awb = input("Enter AWB: ").strip()

    shipment = tms.get_shipment(awb)

    print("Status:", shipment.get("status"))
    print("Payment mode:", shipment.get("payment_mode"))
    print("Opted out:", shipment.get("opted_out"))

    print("\nTimeline events:")

    for event in shipment.get("timeline", []):
        print(
            event.get("at"),
            event.get("event")
        )

finally:
    tms.close()