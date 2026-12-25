"""Bounded paginated ingestion for the configured sandbox tenant only."""
import hashlib
import os
import threading

from app.agent import shipment_lock
from app.conversations import start_conversation
from app.database import get_db
from app.tms.client import TMSClient

_POLL_LOCK = threading.Lock()


def demo_scope():
    key = os.getenv("TMS_API_KEY", "")
    if not key:
        raise RuntimeError("TMS_API_KEY is not configured")
    return hashlib.sha256(key.encode()).hexdigest()


def sync_next_page():
    """One page per invocation. Keep a durable cursor and retry incomplete pages."""
    if not _POLL_LOCK.acquire(blocking=False):
        return {"busy": True}
    tms = None
    try:
        scope = demo_scope()
        per_page = max(1, min(50, int(os.getenv("POLL_PAGE_SIZE", "10"))))
        with get_db() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS poll_cursor (
                tenant_scope TEXT PRIMARY KEY,
                next_page INTEGER NOT NULL DEFAULT 1,
                per_page INTEGER NOT NULL,
                synced_at TEXT
            )""")
            row = conn.execute("SELECT next_page, per_page FROM poll_cursor WHERE tenant_scope=?", (scope,)).fetchone()
            page = row["next_page"] if row and row["per_page"] == per_page else 1
        tms = TMSClient(os.environ["TMS_BASE_URL"], os.environ["TMS_API_KEY"])
        result = tms.get_ndr_page(page=page, per_page=per_page)
        started = skipped = failed = 0
        for event in result["data"]:
            try:
                awb, ndr_id = event["awb"], event["ndr_id"]
                # Same lock as customer and operator activity prevents a race with STOP.
                with shipment_lock(scope, awb):
                    with get_db() as conn:
                        exists = conn.execute("SELECT 1 FROM conversations WHERE tenant_scope=? AND ndr_id=?", (scope, ndr_id)).fetchone()
                        suppressed = conn.execute("SELECT 1 FROM shipment_optouts WHERE tenant_scope=? AND awb=?", (scope, awb)).fetchone()
                    if exists:
                        if event.get("brand"):
                            with get_db() as conn:
                                conn.execute("UPDATE conversations SET brand=? WHERE tenant_scope=? AND ndr_id=? AND brand=''",
                                             (str(event["brand"])[:100], scope, ndr_id))
                        skipped += 1
                        continue
                    # Never initiate contact if the sandbox shipment has already opted out.
                    shipment = tms.get_shipment(awb) if not suppressed else {}
                    opted_out = bool(suppressed) or shipment.get("opted_out") is True
                    reply = start_conversation(event, os.environ["TMS_API_KEY"], opted_out=opted_out)
                    if reply["messages"]:
                        started += 1
                    else:
                        skipped += 1
            except Exception as exc:
                # Don't skip this page on a partial failure. Existing NDRs dedupe on replay.
                print("Poll event:", type(exc).__name__)
                failed += 1
        next_page = page if failed else (result.get("next_page") or 1)
        with get_db() as conn:
            conn.execute("""INSERT INTO poll_cursor (tenant_scope,next_page,per_page,synced_at)
            VALUES (?,?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(tenant_scope) DO UPDATE SET next_page=excluded.next_page,
            per_page=excluded.per_page,synced_at=CURRENT_TIMESTAMP""", (scope, next_page, per_page))
        return {"busy": False, "page": page, "scanned": len(result["data"]),
                "started": started, "skipped": skipped, "failed": failed, "next_page": next_page}
    finally:
        if tms is not None:
            tms.close()
        _POLL_LOCK.release()
