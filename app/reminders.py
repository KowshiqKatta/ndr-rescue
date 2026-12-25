"""One reminder, then human handoff. The worker uses the same per-shipment lock."""
import os
from app.agent import shipment_lock, is_suppressed, save_reply, say
from app.database import get_db


def run_reminders():
    # Small configurable intervals for demo tests; defaults are pilot assumptions.
    initial = max(1, int(os.getenv("REMINDER_AFTER_MINUTES", "20")))
    handoff = max(1, int(os.getenv("HANDOFF_AFTER_MINUTES", "20")))
    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM conversations
            WHERE state IN ('COLLECTING_DETAILS', 'AWAITING_CONFIRMATION')
              AND updated_at <= datetime('now', '-1 minute')
        """).fetchall()
    for row in rows:
        with shipment_lock(row["tenant_scope"], row["awb"]):
            with get_db() as conn:
                c = dict(conn.execute("SELECT * FROM conversations WHERE id=?", (row["id"],)).fetchone())
                if is_suppressed(conn, c) or c["state"] not in ("COLLECTING_DETAILS", "AWAITING_CONFIRMATION"):
                    continue
                reminder = conn.execute(
                    "SELECT 1 FROM timeline_events WHERE conversation_id=? AND event_type='REMINDER_SENT'",
                    (c["id"],)).fetchone()
                threshold = handoff if reminder else initial
                eligible = conn.execute(
                    "SELECT updated_at <= datetime('now', ?) AS due FROM conversations WHERE id=?",
                    (f"-{threshold} minutes", c["id"])).fetchone()["due"]
                if not eligible:
                    continue
                if reminder:
                    conn.execute("UPDATE conversations SET state='HUMAN_TAKEOVER', pending_action=NULL, updated_at=CURRENT_TIMESTAMP WHERE id=?", (c["id"],))
                    conn.execute("INSERT INTO timeline_events (conversation_id,event_type,details) VALUES (?, 'HUMAN_TAKEOVER', 'No response after reminder')", (c["id"],))
                    continue
                # Atomically store the reminder and its marker. Never enqueue twice.
                import uuid
                conn.execute("INSERT INTO messages (id,conversation_id,role,content) VALUES (?,?,'agent',?)",
                             (uuid.uuid4().hex, c["id"], say(c["language"] or "en", "reminder")))
                conn.execute("INSERT INTO timeline_events (conversation_id,event_type,details) VALUES (?, 'REMINDER_SENT', NULL)", (c["id"],))
                conn.execute("UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (c["id"],))
