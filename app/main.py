import os
import asyncio
from contextlib import suppress
import httpx

from contextlib import asynccontextmanager
from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from app.database import init_database
from app.conversations import start_conversation
from app.tms.client import TMSClient
from app.agent import process_message, shipment_lock
from app.reminders import run_reminders
from app.poller import sync_next_page
from app.ops import router as ops_router
import hashlib

async def reminder_worker():
    while True:
        try:
            await asyncio.to_thread(run_reminders)
        except Exception as exc:
            print("Reminder worker:", type(exc).__name__)
        await asyncio.sleep(15)


async def poll_worker():
    while True:
        try:
            if os.getenv("ENABLE_POLLING", "false").lower() == "true":
                await asyncio.to_thread(sync_next_page)
        except Exception as exc:
            print("Polling worker:", type(exc).__name__)
        await asyncio.sleep(max(15, int(os.getenv("POLL_INTERVAL_SECONDS", "60"))))


@asynccontextmanager
async def lifespan(app):
    init_database()
    workers = [asyncio.create_task(reminder_worker()), asyncio.create_task(poll_worker())]
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        for worker in workers:
            with suppress(asyncio.CancelledError):
                await worker


app = FastAPI(
    title="NDR Rescue",
    lifespan=lifespan
)


app.include_router(ops_router)


@app.middleware("http")
async def protect_channel_responses(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(("/api/ops", "/api/chat", "/chat", "/ops")):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(
        status_code=422,
        content={"detail": "Invalid request"}
    )


class StartConversationRequest(BaseModel):

    awb: str = Field(
        pattern=r"^[A-Za-z0-9_-]{1,100}$"
    )

    tms_api_key: SecretStr


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/eval/conversations")
def create_conversation(
    request: StartConversationRequest
):

    if os.getenv("ENABLE_EVAL", "").lower() != "true":
        raise HTTPException(404)

    api_key = request.tms_api_key.get_secret_value()

    if not api_key:
        raise HTTPException(400, "Missing API key")

    tms = TMSClient(
        base_url=os.environ["TMS_BASE_URL"],
        api_key=api_key
    )

    try:

        event = tms.get_ndr_by_awb(request.awb)

        if event is None:
            raise HTTPException(404, "Open NDR not found")

        shipment = tms.get_shipment(request.awb)
        with shipment_lock(hashlib.sha256(api_key.encode()).hexdigest(), request.awb):
            return start_conversation(event, api_key, opted_out=shipment.get("opted_out") is True)

    except httpx.HTTPStatusError as exc:

        if exc.response.status_code in (401, 403):
            raise HTTPException(401, "Invalid TMS credentials")

        raise HTTPException(502, "TMS request failed")

    except httpx.TransportError:
        raise HTTPException(502, "TMS unavailable")

    finally:
        tms.close()

class CustomerMessageRequest(BaseModel):

    text: str = Field(
        min_length=1,
        max_length=4000
    )


@app.post("/api/eval/conversations/{id}/messages")
def receive_customer_message(
    id: str,
    request: CustomerMessageRequest
):

    if os.getenv("ENABLE_EVAL", "").lower() != "true":
        raise HTTPException(404)

    try:

        return process_message(
            id,
            request.text
        )

    except KeyError:

        raise HTTPException(
            404,
            "Conversation not found"
        )