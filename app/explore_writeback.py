import os
import json
import uuid
from pathlib import Path
from datetime import datetime, timezone, timedelta

from dotenv import load_dotenv
from app.tms.client import TMSClient

load_dotenv()

journal = Path("data/live_reattempt.json")
journal.parent.mkdir(exist_ok=True)

if journal.exists():

    action = json.loads(
        journal.read_text(encoding="utf-8")
    )

    print("Reusing previously stored action.")

else:

    ist = timezone(timedelta(hours=5, minutes=30))
    tomorrow = datetime.now(ist).date() + timedelta(days=1)

    if tomorrow.weekday() == 6:
        tomorrow += timedelta(days=1)

    action = {
        "awb": input("Enter fresh test shipment AWB: ").strip(),
        "date": tomorrow.isoformat(),
        "slot": "morning",
        "idempotency_key": str(uuid.uuid4())
    }

    journal.write_text(
        json.dumps(action, indent=2),
        encoding="utf-8"
    )

    print("Action saved before execution.")


tms = TMSClient(
    base_url=os.environ["TMS_BASE_URL"],
    api_key=os.environ["TMS_API_KEY"]
)


def inspect_shipment(label, shipment):

    print(f"\n{label}")
    print("Response fields:", list(shipment.keys()))
    print("Status:", shipment.get("status"))

    timeline = shipment.get("timeline")

    if isinstance(timeline, list):
        print("Timeline count:", len(timeline))

        if timeline and isinstance(timeline[-1], dict):
            print(
                "Latest timeline event fields:",
                list(timeline[-1].keys())
            )


try:

    before = tms.get_shipment(action["awb"])
    inspect_shipment("BEFORE WRITE", before)

    result = tms.schedule_reattempt(**action)

    print("\nFirst write response fields:", list(result.keys()))

    after = tms.get_shipment(action["awb"])
    inspect_shipment("AFTER FIRST WRITE", after)

    result = tms.schedule_reattempt(**action)

    print("\nReplay response fields:", list(result.keys()))

    replay = tms.get_shipment(action["awb"])
    inspect_shipment("AFTER REPLAY", replay)

finally:

    tms.close()