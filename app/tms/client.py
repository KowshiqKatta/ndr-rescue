import time

import httpx
import random
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from app.tms.rate_limiter import get_rate_limiter

class TMSClient:

    def __init__(self, base_url, api_key):
        self.client = httpx.Client(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {api_key}"
            },
            timeout=30.0
        )

        self.rate_limiter = get_rate_limiter(
            base_url,
            api_key
        )

    def _wait_for_rate_limit(self):
        self.rate_limiter.wait()

    def get_ndr_page(self, page=1, per_page=50):

        response = self._get_with_retries(
            "/v1/ndr",
            params={
                "status": "open",
                "page": page,
                "per_page": per_page
            }
        )

        return response.json()

    def iter_ndrs(self, max_pages=None):
        page = 1
        pages_fetched = 0

        while page is not None:
            result = self.get_ndr_page(page=page)

            pages_fetched += 1

            print(f"Fetched page {page}")

            yield from result["data"]

            page = result["next_page"]

            if max_pages is not None:
                if pages_fetched >= max_pages:
                    break

    def _retry_after_seconds(self, response):
        value = response.headers.get("Retry-After")

        if not value:
            return 0

        try:
            return max(0, float(value))
        except ValueError:
            try:
                retry_time = parsedate_to_datetime(value)
                now = datetime.now(timezone.utc)

                return max(
                    0,
                    (retry_time - now).total_seconds()
                )
            except (ValueError, TypeError, OverflowError):
                return 0

    def _request_with_retries(
        self,
        method,
        path,
        params=None,
        json_body=None,
        idempotency_key=None
    ):
        method = method.upper()

        if method not in ("GET", "POST"):
            raise ValueError("Unsupported HTTP method")

        headers = {}

        if method == "POST":
            if not idempotency_key:
                raise ValueError("POST requires an idempotency key")

            headers["Idempotency-Key"] = idempotency_key

        max_attempts = 4

        for attempt in range(max_attempts):

            self._wait_for_rate_limit()

            delay = (2 ** attempt) + random.uniform(0, 0.5)

            try:
                response = self.client.request(
                    method,
                    path,
                    params=params,
                    json=json_body,
                    headers=headers
                )

            except httpx.TransportError:

                if attempt == max_attempts - 1:
                    raise

                print(f"Network error. Retrying in {delay:.2f}s")

            else:
                status = response.status_code

                retryable = status == 429 or 500 <= status <= 599

                if not retryable:
                    response.raise_for_status()
                    return response

                if status == 429:
                    delay = max(
                        delay,
                        self._retry_after_seconds(response)
                    )

                    self.rate_limiter.defer(delay)

                if attempt == max_attempts - 1:
                    response.raise_for_status()

                print(f"HTTP {status}. Retrying in {delay:.2f}s")

            time.sleep(delay)

    def _get_with_retries(self, path, params=None):
        return self._request_with_retries(
            "GET",
            path,
            params=params
        )

    def get_shipment(self, awb):
        response = self._get_with_retries(
            f"/v1/shipments/{awb}"
        )

        return response.json()

    def check_pincode(self, pincode):
        response = self._get_with_retries(
            f"/v1/pincodes/{pincode}"
        )

        return response.json()

    def schedule_reattempt(
        self,
        awb,
        date,
        slot,
        idempotency_key
    ):
        response = self._request_with_retries(
            "POST",
            f"/v1/shipments/{awb}/reattempt",
            json_body={
                "date": date,
                "slot": slot,
                "note": "Customer confirmed via NDR Rescue"
            },
            idempotency_key=idempotency_key
        )

        return response.json()

    def update_address(
        self, awb, address, idempotency_key
    ):
        return self._request_with_retries(
            "POST",
            f"/v1/shipments/{awb}/address",
            json_body=address,
            idempotency_key=idempotency_key
        ).json()

    def switch_to_prepaid(self, awb, idempotency_key):
        return self._request_with_retries(
            "POST",
            f"/v1/shipments/{awb}/payment-mode",
            json_body={"mode": "prepaid"},
            idempotency_key=idempotency_key
        ).json()

    def mark_rto(self, awb, reason, idempotency_key):
        return self._request_with_retries(
            "POST",
            f"/v1/shipments/{awb}/rto",
            json_body={"reason": reason},
            idempotency_key=idempotency_key
        ).json()

    def opt_out(self, awb, idempotency_key):
        return self._request_with_retries(
            "POST",
            f"/v1/shipments/{awb}/opt-out",
            json_body={},
            idempotency_key=idempotency_key
        ).json()

    def get_ndr_by_awb(self, awb):

        response = self._get_with_retries(
            "/v1/ndr",
            params={
                "awb": awb,
                "status": "open",
                "page": 1,
                "per_page": 50
            }
        )

        events = response.json()["data"]

        matches = [
            event for event in events
            if event["awb"] == awb
        ]

        if not matches:
            return None

        return max(
            matches,
            key=lambda event: (
                event.get("attempt_no", 0),
                event.get("attempted_at", "")
            )
        )

    def close(self):
        self.client.close()