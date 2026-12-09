"""FastAPI backend. Streamlit calls these endpoints. Requests and errors are logged with timing."""

import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import service
from app.config import get_settings
from app.db import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("finassist")

PDF_MAGIC = b"%PDF-"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="FinAssist", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("%s %s failed", request.method, request.url.path)
        raise
    elapsed_ms = (time.perf_counter() - started) * 1000
    log.info("%s %s %s %.1f ms", request.method, request.url.path, response.status_code, elapsed_ms)
    return response


def _user(x_user: Optional[str]) -> str:
    return (x_user or "demo-user").strip()[:100]


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, service.NotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, service.BadRequest):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail="Internal error. Check the server log.")


class ChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    invoice_id: Optional[int] = None
    prompt_version: Optional[Literal["v1", "v2"]] = None


class FeedbackRequest(BaseModel):
    question: str = Field(max_length=2000)
    answer: str = Field(max_length=4000)
    rating: int = Field(ge=1, le=5)


class DecisionRequest(BaseModel):
    decision: Literal["Approved", "Rejected"]
    comment: str = Field(min_length=3, max_length=1000)


@app.get("/health")
def health():
    return {"status": "ok", "prompt_version": get_settings().prompt_version}


@app.post("/invoices")
async def upload_invoice(
    file: UploadFile = File(...),
    corrections: str = Form(default="{}"),
    x_user: Optional[str] = Header(default=None),
):
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File is larger than {get_settings().max_upload_mb} MB")
    if not data.startswith(PDF_MAGIC):
        raise HTTPException(status_code=415, detail="Only PDF files are accepted")
    try:
        corrections_dict = json.loads(corrections or "{}")
        if not isinstance(corrections_dict, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="corrections must be a JSON object")

    try:
        return service.process_upload(data, (file.filename or "invoice.pdf"), corrections_dict, _user(x_user))
    except (service.BadRequest, service.NotFound) as exc:
        raise _http_error(exc)
    except Exception as exc:
        log.exception("Upload failed")
        raise _http_error(exc)


@app.get("/invoices")
def list_invoices(status: Optional[str] = None):
    return service.list_invoices(status)


@app.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: int):
    try:
        return service.get_invoice(invoice_id)
    except service.NotFound as exc:
        raise _http_error(exc)


@app.post("/chat")
def chat(body: ChatRequest, x_user: Optional[str] = Header(default=None)):
    try:
        return service.answer_question(body.question, body.invoice_id, _user(x_user), body.prompt_version)
    except service.NotFound as exc:
        raise _http_error(exc)
    except Exception as exc:
        log.exception("Chat failed")
        raise _http_error(exc)


@app.post("/invoices/{invoice_id}/email")
def draft_email(invoice_id: int, x_user: Optional[str] = Header(default=None)):
    try:
        return service.draft_vendor_email(invoice_id, _user(x_user))
    except (service.NotFound, service.BadRequest) as exc:
        raise _http_error(exc)
    except Exception as exc:
        log.exception("Email draft failed")
        raise _http_error(exc)


@app.post("/invoices/{invoice_id}/decision")
def decide(invoice_id: int, body: DecisionRequest, x_user: Optional[str] = Header(default=None)):
    try:
        return service.record_decision(invoice_id, body.decision, body.comment, _user(x_user))
    except (service.NotFound, service.BadRequest) as exc:
        raise _http_error(exc)


@app.post("/feedback", status_code=201)
def feedback(body: FeedbackRequest, x_user: Optional[str] = Header(default=None)):
    service.save_feedback(body.question, body.answer, body.rating, _user(x_user))
    return {"saved": True}
