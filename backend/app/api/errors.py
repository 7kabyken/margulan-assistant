import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.auth import OperatorUnauthorized
from app.schemas.api import Error
from app.services.admission import AdmissionError
from app.services.gemini import GeminiError
from app.services.rag import RAGError

logger = logging.getLogger(__name__)

MESSAGES = {
    401: "Operator token required or invalid",
    403: "Operation not permitted",
    404: "Resource not found",
    405: "Method not allowed",
    409: "Duplicate or invalid state",
    413: "File too large",
    415: "Unsupported file format",
    422: "Invalid request",
    429: "Request limit exceeded",
    500: "Internal error",
    502: "Invalid provider output",
    503: "Dependency unavailable",
    504: "Provider timeout",
}


class APIError(Exception):
    def __init__(self, status: int, code: str, *, retryable: bool = False):
        self.status = status
        self.code = code
        self.retryable = retryable


def error_responses(*statuses: int) -> dict:
    return {status: {"model": Error, "description": MESSAGES[status]} for status in statuses}


def _response(error: APIError, headers: dict | None = None) -> JSONResponse:
    body = Error(request_id=uuid4(), code=error.code, message=MESSAGES[error.status], retryable=error.retryable)
    return JSONResponse(status_code=error.status, content=body.model_dump(mode="json"), headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(APIError)
    async def api_error(_request: Request, error: APIError):
        return _response(error)

    @app.exception_handler(OperatorUnauthorized)
    async def unauthorized(_request: Request, _error: OperatorUnauthorized):
        return _response(APIError(401, "operator_unauthorized"))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        return _response(APIError(422, "invalid_request"))

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, error: HTTPException):
        status = 422 if error.status_code == 400 else error.status_code
        if status not in MESSAGES:
            status = 500
        code = {404: "not_found", 405: "method_not_allowed", 422: "invalid_request"}.get(status, "http_error")
        return _response(APIError(status, code), error.headers)

    @app.exception_handler(GeminiError)
    async def provider_error(_request: Request, error: GeminiError):
        status = {"rate_limited": 429, "timeout": 504, "invalid_output": 502}.get(error.code, 503)
        return _response(APIError(status, f"gemini_{error.code}", retryable=error.retryable))

    @app.exception_handler(RAGError)
    async def rag_error(_request: Request, error: RAGError):
        code = str(error)
        if code == "invalid_model_output":
            return _response(APIError(502, code))
        if code in {"gemini_not_configured", "source_registry_unavailable", "corpus_changed"}:
            return _response(APIError(503, code, retryable=code != "gemini_not_configured"))
        return _response(APIError(500, "internal_error"))

    @app.exception_handler(AdmissionError)
    async def registry_error(_request: Request, _error: AdmissionError):
        return _response(APIError(503, "source_registry_unavailable", retryable=True))

    @app.middleware("http")
    async def unexpected_error(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as error:
            logger.error("HTTP request failed (%s)", type(error).__name__)
            return _response(APIError(500, "internal_error"))
