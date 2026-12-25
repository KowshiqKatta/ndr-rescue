"""Operations API and sandbox-only customer web channel. No API keys leave the server."""
import os
import secrets
import statistics
import uuid
from pathlib import Path
from typing import Literal
import hashlib

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from urllib.parse import urlsplit
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from app.agent import process_message, shipment_lock, is_suppressed, normalize, STOP_PHRASES
from app.database import get_db
from app.conversations import start_conversation
from app.poller import demo_scope, sync_next_page
from app.tms.client import TMSClient

router = APIRouter()
basic = HTTPBasic(auto_error=False)
WEB = Path(__file__).parent / "web"
ACTIVE = {"COLLECTING_DETAILS", "AWAITING_CONFIRMATION", "HUMAN_TAKEOVER"}
TERMINAL = {"RESOLVED", "CLOSED", "OPTED_OUT"}


def require_ops(request: Request, credentials: HTTPBasicCredentials | None = Depends(basic)):
    # Block cross-origin browser mutations (Basic credentials may be cached).
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
        parsed = urlsplit(origin)
        if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != request.headers.get("host","").lower():
            raise HTTPException(403, "Cross-origin mutation blocked")
    expected = os.getenv("OPS_PASSWORD", "")
    if not expected:
        raise HTTPException(503, "Operations login is not configured")
    username = os.getenv("OPS_USERNAME", "ops")
    if credentials is None:
        raise HTTPException(401, "Login required", headers={"WWW-Authenticate": 'Basic realm="NDR Rescue Operations"'})
    name_ok = secrets.compare_digest(credentials.username.encode(), username.encode())
    password_ok = secrets.compare_digest(credentials.password.encode(), expected.encode())
    if not (name_ok and password_ok):
        raise HTTPException(401, "Invalid login", headers={"WWW-Authenticate": 'Basic realm="NDR Rescue Operations"'})


def scope_or_503():
    try:
        return demo_scope()
    except RuntimeError:
        raise HTTPException(503, "Demo TMS key not configured")


def select_conversation(conn, cid):
    # ID is a random 128-bit capability. Only demo-tenant conversations are exposed.
    if len(cid) != 32 or any(c not in "0123456789abcdef" for c in cid):
        raise HTTPException(404, "Conversation not found")
    row = conn.execute("SELECT * FROM conversations WHERE id=? AND tenant_scope=?", (cid, scope_or_503())).fetchone()
    if row is None:
        raise HTTPException(404, "Conversation not found")
    return dict(row)


def effective_state(conn, c):
    return "OPTED_OUT" if is_suppressed(conn, c) else c["state"]


def public_messages(conn, cid):
    # Agent deliberately stores redacted history. Never expose pending/action payloads.
    return [dict(r) for r in conn.execute(
        "SELECT id,role,content,created_at FROM messages WHERE conversation_id=? ORDER BY rowid", (cid,))]


@router.get("/", include_in_schema=False)
def landing():
    return RedirectResponse("/ops", status_code=307)


@router.get("/ops", dependencies=[Depends(require_ops)], include_in_schema=False)
def console_page():
    return FileResponse(WEB / "ops.html", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/chat/{cid}", include_in_schema=False)
def chat_page(cid: str):
    with get_db() as conn:
        select_conversation(conn, cid)
    return FileResponse(WEB / "chat.html", headers={"Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"})


@router.get("/api/ops/summary", dependencies=[Depends(require_ops)])
def summary():
    scope = scope_or_503()
    with get_db() as conn:
        rows = conn.execute("""
            SELECT c.*,
              EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=c.id AND m.role='agent') AS contacted,
              EXISTS (SELECT 1 FROM actions a WHERE a.conversation_id=c.id AND a.status='SUCCESS'
                  AND a.action_type IN ('reattempt','address_update','prepaid')) AS rescued,
              EXISTS (SELECT 1 FROM actions a WHERE a.conversation_id=c.id AND a.status IN ('UNKNOWN','PENDING')) AS needs_review,
              (SELECT MIN(t.created_at) FROM timeline_events t WHERE t.conversation_id=c.id
                AND t.event_type IN ('RESOLVED','CLOSED','OPTED_OUT')) AS finished_at
            FROM conversations c WHERE c.tenant_scope=?
        """, (scope,)).fetchall()
        opted = {x[0] for x in conn.execute("SELECT awb FROM shipment_optouts WHERE tenant_scope=?", (scope,))}
        states = [("OPTED_OUT" if r["awb"] in opted else r["state"]) for r in rows]
        contact = sum(bool(r["contacted"]) for r in rows)
        resolved = sum(bool(r["contacted"]) and state in TERMINAL for r,state in zip(rows, states))
        rescued = sum(bool(r["rescued"]) and bool(r["contacted"]) for r in rows)
        # Time to first terminal event; excludes uncontacted/suppressed records.
        from datetime import datetime
        durations = [
            max(0, (datetime.fromisoformat(r["finished_at"]) - datetime.fromisoformat(r["created_at"])).total_seconds()/60)
            for r in rows if r["contacted"] and r["finished_at"] and r["created_at"]
        ]
        return {"total": len(rows), "contacted": contact, "resolved": resolved, "rescued": rescued,
                "rescued_pct": round(100*rescued/contact, 1) if contact else 0,
                "median_minutes": round(statistics.median(durations),1) if durations else None,
                "takeover": states.count("HUMAN_TAKEOVER"),
                "needs_review": sum(bool(r["needs_review"]) for r in rows),
                "opted_out": states.count("OPTED_OUT"),
                "definition": "Rescued = NDR conversations with a verified reattempt, address update or prepaid initiation; not confirmed deliveries."}


@router.get("/api/ops/conversations", dependencies=[Depends(require_ops)])
def conversation_list(
    state: str = "", language: str = "", reason: str = "",
    search: str = Query("", max_length=100),
    page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=100)
):
    scope = scope_or_503()
    with get_db() as conn:
        # SQL filters are parameterized. Never return encrypted credentials/payloads.
        base = """WITH items AS (
            SELECT c.id,c.awb,c.ndr_id,c.language,c.brand,c.created_at,c.updated_at,
              CASE WHEN EXISTS(SELECT 1 FROM shipment_optouts o WHERE o.tenant_scope=c.tenant_scope AND o.awb=c.awb)
                   THEN 'OPTED_OUT' ELSE c.state END AS state,
              COALESCE((SELECT details FROM timeline_events t WHERE t.conversation_id=c.id
                   AND t.event_type='CONVERSATION_STARTED' ORDER BY t.id LIMIT 1),'') AS reason,
              EXISTS (SELECT 1 FROM actions a WHERE a.conversation_id=c.id AND a.status IN ('UNKNOWN','PENDING')) AS needs_review
            FROM conversations c WHERE tenant_scope=?
        ) """
        filters = ["1=1"]; params = [scope]
        if state:
            filters.append("state=?"); params.append(state)
        if language:
            filters.append("language=?"); params.append(language)
        if reason:
            filters.append("reason=?"); params.append(reason)
        if search:
            filters.append("(instr(lower(awb),lower(?))>0 OR instr(lower(ndr_id),lower(?))>0)")
            params.extend([search, search])
        where = " WHERE " + " AND ".join(filters)
        total = conn.execute(base + "SELECT COUNT(*) FROM items" + where, params).fetchone()[0]
        rows = conn.execute(base + "SELECT * FROM items" + where + " ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
                            [*params,per_page,(page-1)*per_page]).fetchall()
        return {"items":[dict(r) for r in rows],"total":total,"page":page,"per_page":per_page}


@router.get("/api/ops/conversations/{cid}", dependencies=[Depends(require_ops)])
def conversation_detail(cid: str):
    with get_db() as conn:
        c = select_conversation(conn, cid)
        messages = public_messages(conn, cid)
        timeline = [dict(r) for r in conn.execute("""
            SELECT t.event_type, t.details, t.created_at, c.ndr_id
            FROM timeline_events t
            JOIN conversations c ON c.id = t.conversation_id
            WHERE c.tenant_scope = ? AND c.awb = ?
            ORDER BY t.id
        """, (c["tenant_scope"], c["awb"]))]
        actions = [dict(r) for r in conn.execute("SELECT action_type,status,created_at,updated_at FROM actions WHERE conversation_id=? ORDER BY created_at,rowid", (cid,))]
        return {"id":cid,"awb":c["awb"],"ndr_id":c["ndr_id"],"language":c["language"],
                "state":effective_state(conn,c),"brand":c["brand"],"messages":messages,"timeline":timeline,"actions":actions}


class StartRequest(BaseModel):
    awb: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")


@router.post("/api/ops/start", dependencies=[Depends(require_ops)])
def start_demo(request: StartRequest):
    scope = scope_or_503()
    api_key = os.environ["TMS_API_KEY"]
    tms = TMSClient(os.environ["TMS_BASE_URL"], api_key)
    try:
        event = tms.get_ndr_by_awb(request.awb)
        if event is None:
            raise HTTPException(404, "No open NDR for this AWB")
        with shipment_lock(scope, request.awb):
            shipment = tms.get_shipment(request.awb)
            return start_conversation(event, api_key, opted_out=shipment.get("opted_out") is True)
    except httpx.HTTPError:
        raise HTTPException(502, "TMS unavailable")
    finally:
        tms.close()


@router.post("/api/ops/sync", dependencies=[Depends(require_ops)])
def sync():
    try:
        return sync_next_page()
    except Exception as exc:
        print("Manual sync:", type(exc).__name__)
        raise HTTPException(502, "Could not sync the TMS page")


@router.post("/api/ops/conversations/{cid}/takeover", dependencies=[Depends(require_ops)])
def takeover(cid: str):
    with get_db() as conn:
        c = select_conversation(conn,cid)
    with shipment_lock(c["tenant_scope"],c["awb"]):
        with get_db() as conn:
            c = select_conversation(conn,cid)
            if effective_state(conn,c) not in ACTIVE:
                raise HTTPException(409, "Conversation is not available for takeover")
            if c["state"] != "HUMAN_TAKEOVER":
                conn.execute("UPDATE conversations SET state='HUMAN_TAKEOVER', pending_action=NULL, updated_at=CURRENT_TIMESTAMP WHERE id=?", (cid,))
                conn.execute("INSERT INTO timeline_events (conversation_id,event_type,details) VALUES (?, 'OPERATOR_TAKEOVER', NULL)", (cid,))
    return {"state":"HUMAN_TAKEOVER"}


# Human-selected replies keep this demo free of unsupported promises and PII.
OPERATOR_REPLIES = {
    "en": {"review": "I am reviewing your delivery request personally. Thank you for your patience.",
           "clarify": "Could you clarify how you would like us to proceed with your delivery?",
           "received": "Thank you. I have received your message and am reviewing the issue."},
    "hinglish": {"review": "Main aapki delivery request check kar raha hoon. Dhanyavaad.",
                "clarify": "Please batayein delivery ke liye aap kya chahenge?",
                "received": "Aapka message mil gaya hai. Main issue check kar raha hoon."},
    "hi": {"review": "मैं आपकी डिलीवरी के अनुरोध की जाँच कर रहा हूँ। धन्यवाद।",
           "clarify": "कृपया बताएं कि आप डिलीवरी के लिए क्या चाहते हैं?",
           "received": "आपका संदेश मिल गया है। मैं इसकी जाँच कर रहा हूँ।"},
    "ta": {"review": "உங்கள் டெலிவரி கோரிக்கையை நான் நேரடியாகச் சரிபார்க்கிறேன். நன்றி.",
           "clarify": "டெலிவரியை எப்படித் தொடர வேண்டும் என்று சொல்லுங்கள்.",
           "received": "உங்கள் செய்தி கிடைத்தது. சிக்கலைச் சரிபார்க்கிறேன்."}
}

class OperatorMessage(BaseModel):
    template: Literal["review", "clarify", "received"]


@router.post("/api/ops/conversations/{cid}/reply", dependencies=[Depends(require_ops)])
def reply(cid: str, request: OperatorMessage):
    with get_db() as conn:
        c = select_conversation(conn, cid)
    with shipment_lock(c["tenant_scope"],c["awb"]):
        with get_db() as conn:
            c = select_conversation(conn, cid)
            if effective_state(conn,c) != "HUMAN_TAKEOVER":
                raise HTTPException(409, "Take over an active conversation first")
            message = OPERATOR_REPLIES.get(c["language"], OPERATOR_REPLIES["en"])[request.template]
            conn.execute("INSERT INTO messages(id,conversation_id,role,content) VALUES(?,?,'operator',?)",
                         (uuid.uuid4().hex,cid,message))
            conn.execute("INSERT INTO timeline_events(conversation_id,event_type,details) VALUES(?,'OPERATOR_REPLY',?)",
                         (cid,request.template))
            conn.execute("UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (cid,))
    return {"messages":[{"text":message}]}


@router.get("/api/chat/{cid}")
def chat_history(cid: str):
    with get_db() as conn:
        c = select_conversation(conn, cid)
        return {"id":cid,"state":effective_state(conn,c),"language":c["language"],
                "messages":public_messages(conn,cid)}


class ChatMessage(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/api/chat/{cid}/messages")
def chat_send(cid: str, request: ChatMessage):
    # Read-only check confines this public channel to conversations in the demo tenant.
    with get_db() as conn:
        c = select_conversation(conn,cid)
        state_before=effective_state(conn,c)
    reply = process_message(cid, request.text)
    # During human takeover, customer text is recorded but the bot does not respond
    # in the customer channel. STOP must still be acknowledged once by the core agent.
    if state_before == "HUMAN_TAKEOVER" and normalize(request.text) not in STOP_PHRASES:
        return {"messages":[]}
    return reply
