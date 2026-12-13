from hmac import compare_digest
from typing import Annotated
from uuid import uuid4

from fastapi import Request, Security
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

OPERATOR_HEADER = "X-Operator-Token"
_operator_key = APIKeyHeader(name=OPERATOR_HEADER, scheme_name="OperatorToken", auto_error=False)


class OperatorUnauthorized(Exception):
    pass


def check_operator(configured: str, supplied: str | None) -> None:
    if not configured.strip() or supplied is None or not compare_digest(configured.encode(), supplied.encode()):
        raise OperatorUnauthorized


async def require_operator(
    request: Request, supplied: Annotated[str | None, Security(_operator_key)]
) -> None:
    configured = request.app.state.settings.operator_token.get_secret_value()
    if len(request.headers.getlist(OPERATOR_HEADER)) != 1:
        raise OperatorUnauthorized
    check_operator(configured, supplied)


async def operator_error(_request: Request, _error: OperatorUnauthorized) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={
            "request_id": str(uuid4()),
            "code": "operator_unauthorized",
            "message": "Operator token required or invalid",
            "retryable": False,
        },
    )
