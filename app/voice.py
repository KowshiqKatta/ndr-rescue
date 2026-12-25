"""Optional, explicitly armed outbound voice escalation for a single test AWB.

Never call seeded/synthetic customer phone numbers. The recipient is an
operator-owned, provider-verified opted-in test number configured privately.
No automatic retry of a potentially accepted call.
"""
import hashlib
import os
import re
import httpx
from app.database import get_db

TRIAL_URL = "https://webhooks.twilio.com/v1/Voice/Template/voice_text_to_speech"
DELIVERY_TWIML = ('<Response><Say>We could not reach you about a delivery request. '
                  'Please return to the delivery support chat or contact the operations team. '
                  'Thank you.</Say></Response>')
E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def config():
    if os.getenv("VOICE_MODE", "disabled").lower() != "twilio":
        return None
    values = {name: os.getenv(name, "").strip() for name in (
        "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM",
        "VOICE_TEST_TO", "VOICE_TEST_AWB", "TMS_API_KEY")}
    if not all(values.values()):
        return None
    if not E164.fullmatch(values["TWILIO_FROM"]) or not E164.fullmatch(values["VOICE_TEST_TO"]):
        return None
    if not re.fullmatch(r"AC[0-9a-fA-F]{32}", values["TWILIO_ACCOUNT_SID"]):
        return None
    mode = os.getenv("VOICE_INSTRUCTIONS", "trial_template")
    if mode not in ("trial_template", "delivery_message"):
        return None
    return values, mode


def _event(cid, event, details=None):
    with get_db() as conn:
        conn.execute("INSERT INTO timeline_events(conversation_id,event_type,details) VALUES(?,?,?)",
                     (cid, event, details))


def initiate_call(values, mode):
    sid = values["TWILIO_ACCOUNT_SID"]
    data = {"To": values["VOICE_TEST_TO"], "From": values["TWILIO_FROM"]}
    if mode == "trial_template":
        data["Url"] = TRIAL_URL
    else:
        data["Twiml"] = DELIVERY_TWIML
    # No automatic retries, so lost acknowledgements don't trigger two calls.
    with httpx.Client(timeout=20.0) as client:
        response = client.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json",
                               auth=(sid, values["TWILIO_AUTH_TOKEN"]), data=data)
        response.raise_for_status()
        result = response.json()
    call_sid, status = str(result.get("sid", "")), str(result.get("status", ""))
    if not re.fullmatch(r"CA[0-9a-fA-F]{32}", call_sid) or status not in (
        "queued", "initiated", "ringing", "in-progress", "completed", "busy",
        "failed", "no-answer", "canceled"
    ):
        raise ValueError("Unrecognized call response")
    return call_sid, status


def maybe_voice_call(cid):
    """Called under the reminder worker's shipment lock AFTER handoff commit."""
    settings = config()
    if settings is None:
        return
    values, mode = settings
    demo_scope = hashlib.sha256(values["TMS_API_KEY"].encode()).hexdigest()
    with get_db() as conn:
        row = conn.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
        if row is None:
            return
        c = dict(row)
        if c["tenant_scope"] != demo_scope or c["awb"] != values["VOICE_TEST_AWB"] or c["state"] != "HUMAN_TAKEOVER":
            return
        if conn.execute("SELECT 1 FROM shipment_optouts WHERE tenant_scope=? AND awb=?", (demo_scope, c["awb"])).fetchone():
            return
        if conn.execute("SELECT 1 FROM messages WHERE conversation_id=? AND role='customer'", (cid,)).fetchone():
            return
        if not conn.execute("SELECT 1 FROM timeline_events WHERE conversation_id=? AND event_type='REMINDER_SENT'", (cid,)).fetchone():
            return
        if conn.execute("""SELECT 1 FROM timeline_events t JOIN conversations c ON c.id=t.conversation_id
                         WHERE c.tenant_scope=? AND c.awb=? AND t.event_type='VOICE_CALL_REQUESTED'""",
                        (demo_scope, c["awb"])).fetchone():
            return
    # Recheck remote opt-out immediately before attempting the call. No customer
    # number is retrieved or used as the call destination.
    from app.agent import make_tms
    tms = None
    try:
        tms = make_tms(c)
        if tms.get_shipment(c["awb"]).get("opted_out") is not False:
            _event(cid, "VOICE_SKIPPED", "Remote opt-out status not clear")
            return
    except Exception:
        _event(cid, "VOICE_SKIPPED", "Could not verify contact eligibility")
        return
    finally:
        if tms is not None:
            tms.close()
    _event(cid, "VOICE_CALL_REQUESTED", "Verified test recipient; one attempt")
    try:
        call_sid, status = initiate_call(values, mode)
    except httpx.HTTPStatusError as exc:
        _event(cid, "VOICE_CALL_FAILED", f"Provider HTTP {exc.response.status_code}")
    except Exception:
        _event(cid, "VOICE_CALL_UNKNOWN", "Provider acknowledgement not verified; no automatic retry")
    else:
        _event(cid, "VOICE_CALL_ACCEPTED", f"{status}; {call_sid}")
