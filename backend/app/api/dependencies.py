from typing import Annotated

from fastapi import Depends, Request

from app.api.errors import APIError
from app.repositories.documents import DocumentRepository
from app.services.rag import RAGService
from app.services.retrieval import Retrieval


def get_documents(request: Request) -> DocumentRepository:
    if request.app.state.documents is None:
        raise APIError(500, "sqlite_unavailable", retryable=True)
    return request.app.state.documents


def get_rag(request: Request) -> RAGService:
    if request.app.state.rag is None:
        raise APIError(503, "retrieval_unavailable", retryable=True)
    return request.app.state.rag


def get_retrieval(request: Request) -> Retrieval:
    if request.app.state.retrieval is None:
        raise APIError(503, "retrieval_unavailable", retryable=True)
    return request.app.state.retrieval


Documents = Annotated[DocumentRepository, Depends(get_documents)]
Search = Annotated[Retrieval, Depends(get_retrieval)]
