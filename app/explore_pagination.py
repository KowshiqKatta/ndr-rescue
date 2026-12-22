import os

from dotenv import load_dotenv
from app.tms.client import TMSClient

load_dotenv()

tms = TMSClient(
    base_url=os.environ["TMS_BASE_URL"],
    api_key=os.environ["TMS_API_KEY"]
)

try:
    count = 0
    unique_ids = set()

    for event in tms.iter_ndrs(max_pages=10):
        count += 1
        unique_ids.add(event["ndr_id"])

    print("Total events fetched:", count)
    print("Unique NDR IDs:", len(unique_ids))

finally:
    tms.close()