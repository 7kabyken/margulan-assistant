from uuid import uuid4

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import Search, get_rag
from app.api.errors import APIError, error_responses
from app.core.auth import OperatorKey, require_operator
from app.schemas.api import SearchRequest, SearchResponse
from app.schemas.rag import ChatRequest, ChatResponse, SearchOptions, clean_user_text
from app.services.gemini import embedding_input, request_usage
from app.services.rag import RAGAudit
from app.services.retrieval import select_context

router = APIRouter()


@router.post(
    "/chat", operation_id="chat", responses=error_responses(401, 403, 422, 429, 500, 502, 503, 504),
    openapi_extra={"security": [{}]},
)
async def chat(body: ChatRequest, request: Request, operator_token: OperatorKey) -> ChatResponse:
    """Public read-only chat. An operator token is required when include_debug is true."""
    if body.include_debug:
        await require_operator(request, operator_token)
    # Authorize diagnostics before reporting service availability.
    return await get_rag(request).answer(body, operator_token=operator_token)


@router.post(
    "/search", operation_id="search", dependencies=[Depends(require_operator)],
    responses=error_responses(401, 422, 429, 500, 502, 503, 504),
)
async def search(body: SearchRequest, request: Request, retrieval: Search) -> SearchResponse:
    """Return semantic candidates and selected context without generating an answer."""
    query = embedding_input(clean_user_text(body.query))
    options = SearchOptions(**body.model_dump(exclude={"query"}))
    audit = RAGAudit()
    token = request_usage.set(audit.usage)
    try:
        with audit.time("total"):
            with audit.time("active_snapshot"):
                active = await retrieval.active()
            if active:
                gemini = request.app.state.gemini
                if gemini is None:
                    raise APIError(503, "gemini_not_configured")
                with audit.time("embedding"):
                    vector = await gemini.embed_query(query)
                with audit.time("retrieval"):
                    trace, _ = await retrieval.search(query, vector, options, active)
                with audit.time("revision_recheck"):
                    current = await retrieval.active()
                    if not active.keys() <= current.keys():
                        raise APIError(503, "corpus_changed", retryable=True)
            else:
                trace, _ = select_context(query, options, [], active)
    finally:
        request_usage.reset(token)
    return SearchResponse(request_id=uuid4(), retrieval=trace, timings_ms=audit.timings_ms)
