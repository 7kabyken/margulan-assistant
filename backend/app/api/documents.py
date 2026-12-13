import asyncio
import re
from hashlib import sha256
from pathlib import PurePosixPath
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import ValidationError
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.dependencies import Documents
from app.api.errors import APIError, error_responses
from app.core.auth import require_operator
from app.repositories.files import FileStore
from app.schemas.api import Document, DocumentList, Upload
from app.services.admission import AdmissionError, AdmissionGuard
from app.services.ingestion_queue import DuplicateDocument, QueueUnavailable
from app.services.parser import ParseError, check_format

router = APIRouter()
OPERATOR = [Depends(require_operator)]
FORM_OVERHEAD = 64 * 1024
FORMATS = {"pdf", "txt", "md", "html"}


@router.get(
    "/documents", operation_id="listDocuments", dependencies=OPERATOR,
    responses=error_responses(401, 500),
)
async def list_documents(documents: Documents) -> DocumentList:
    rows = await asyncio.to_thread(documents.list_all)
    return DocumentList(items=[Document.from_row(row) for row in rows], total=len(rows))


@router.get(
    "/documents/{id}", operation_id="getDocument", dependencies=OPERATOR,
    responses=error_responses(401, 404, 422, 500),
)
async def get_document(id: UUID, documents: Documents) -> Document:
    row = await asyncio.to_thread(documents.get, str(id))
    if row is None:
        raise APIError(404, "document_not_found")
    return Document.from_row(row)


class FormTooLarge(MultiPartException):
    pass


async def _read_upload(request: Request, limit: int) -> tuple[Upload, bytes, str]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise APIError(415, "unsupported_media_type")

    async def bounded_body():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit + FORM_OVERHEAD:
                raise FormTooLarge("Multipart body exceeds the limit")
            yield chunk

    parser = MultiPartParser(request.headers, bounded_body(), max_files=1,
                             max_fields=len(Upload.model_fields) - 1, max_part_size=FORM_OVERHEAD)
    try:
        form = await parser.parse()
    except FormTooLarge:
        raise APIError(413, "file_too_large") from None
    except (MultiPartException, MultipartParseError):
        raise APIError(422, "invalid_multipart") from None
    try:
        values = dict(form)
        if len(values) != len(form.multi_items()):
            raise APIError(422, "duplicate_form_field")
        value = values.get("processing_authorized")
        if isinstance(value, str) and value.lower() == "true":
            values["processing_authorized"] = True
        elif isinstance(value, str) and value.lower() == "false":
            raise APIError(403, "processing_not_authorized")
        if any(isinstance(value, UploadFile) for key, value in values.items() if key != "file"):
            raise APIError(422, "invalid_multipart")
        try:
            upload = Upload.model_validate(values)
        except ValidationError:
            raise APIError(422, "invalid_upload_metadata") from None

        filename = upload.file.filename or ""
        if not re.fullmatch(r'[^/\\:<>|"\x00-\x1f\x7f]{1,255}', filename) or filename != filename.strip():
            raise APIError(422, "unsafe_filename")
        format = PurePosixPath(filename).suffix.removeprefix(".").lower()
        if format not in FORMATS:
            raise APIError(415, "unsupported_file_format")
        content = await upload.file.read(limit + 1)
        if len(content) > limit:
            raise APIError(413, "file_too_large")
        if not content:
            raise APIError(422, "empty_file")
        return upload, content, format
    finally:
        await form.close()


def _approve(guard: AdmissionGuard, upload: Upload, content: bytes, format: str):
    try:
        check_format(content, format)
    except ParseError:
        raise APIError(415, "file_format_mismatch") from None
    try:
        source, document = guard.for_digest(sha256(content).hexdigest())
    except AdmissionError as error:
        if str(error) == "invalid_registry":
            raise
        raise APIError(403, "source_not_approved") from None
    if format != document.format:
        raise APIError(415, "file_format_mismatch")
    if upload.source_url is None and not upload.share_original:
        raise APIError(422, "source_reference_required")
    metadata = upload.model_dump(exclude_unset=True, exclude={"file", "processing_authorized"})
    if any(value != getattr(document, key) for key, value in metadata.items()):
        raise APIError(403, "source_metadata_mismatch")
    return source, document


@router.post(
    "/documents", operation_id="uploadDocument", status_code=202, dependencies=OPERATOR,
    responses=error_responses(401, 403, 409, 413, 415, 422, 500, 503),
    openapi_extra={"requestBody": {"required": True, "content": {
        "multipart/form-data": {"schema": {"$ref": "#/components/schemas/Upload"}},
    }}},
)
async def upload_document(request: Request) -> Document:
    """Queue a registry-approved file after storing the original and the uploaded record."""
    upload, content, format = await _read_upload(request, request.app.state.files.max_bytes)
    source, document = await asyncio.to_thread(_approve, request.app.state.guard, upload, content, format)
    queue = request.app.state.ingestion_queue
    if queue is None:
        raise APIError(503, "ingestion_unavailable", retryable=True)
    try:
        row = await queue.submit(source, document, content)
    except DuplicateDocument:
        raise APIError(409, "duplicate_document") from None
    except QueueUnavailable:
        raise APIError(503, "ingestion_queue_unavailable", retryable=True) from None
    return Document.from_row(row)


def _read_original(row, guard: AdmissionGuard, files: FileStore) -> tuple[bytes, str]:
    if row["status"] != "ready" or not row["processing_authorized"] or not row["share_original"]:
        raise APIError(403, "original_not_permitted")
    try:
        _, document = guard.for_digest(row["sha256"])
    except AdmissionError as error:
        if str(error) == "invalid_registry":
            raise APIError(500, "source_registry_unavailable") from None
        raise APIError(403, "original_not_permitted") from None
    if not document.share_original or row["format"] != document.format:
        raise APIError(403, "original_not_permitted")
    try:
        with files.open(row["storage_key"]) as file:
            content = file.read(files.max_bytes + 1)
    except FileNotFoundError:
        raise APIError(404, "original_not_found") from None
    if (len(content) > files.max_bytes or len(content) != row["size_bytes"]
            or sha256(content).hexdigest() != row["sha256"]):
        raise APIError(500, "original_integrity_error")
    return content, document.original_filename


@router.get(
    "/documents/{id}/file", operation_id="getDocumentFile", response_class=Response,
    responses={
        200: {"description": "Permitted file", "content": {
            media: {"schema": {"type": "string", "format": "binary"}}
            for media in ("application/pdf", "application/octet-stream")
        }},
        **error_responses(403, 404, 422, 500),
    },
)
async def get_document_file(id: UUID, request: Request, documents: Documents) -> Response:
    """Return the original only when both the record and current registry permit it."""
    async with request.app.state.delete_lock:
        row = await asyncio.to_thread(documents.get, str(id))
        if row is None:
            raise APIError(404, "document_not_found")
        content, filename = await asyncio.to_thread(
            _read_original, row, request.app.state.guard, request.app.state.files,
        )
    pdf = row["format"] == "pdf"
    return Response(content, media_type="application/pdf" if pdf else "application/octet-stream", headers={
        "Content-Disposition": f"{'inline' if pdf else 'attachment'}; filename*=UTF-8''{quote(filename, safe='')}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    })


@router.delete(
    "/documents/{id}", operation_id="deleteDocument", status_code=204, dependencies=OPERATOR,
    responses=error_responses(401, 404, 409, 422, 500),
)
async def delete_document(id: UUID, request: Request, documents: Documents) -> Response:
    """Withdraw the document from retrieval before removing its local artifacts."""
    ingestion = request.app.state.ingestion
    if ingestion is None:
        raise APIError(500, "deletion_unavailable", retryable=True)
    async with request.app.state.delete_lock:
        row = await asyncio.to_thread(documents.mark_deleting, str(id))
        if row is None:
            raise APIError(404, "document_not_found")
        if row["status"] != "deleting":
            raise APIError(409, "document_ingestion_in_progress")
        await ingestion.remove_marked(row["id"], row["storage_key"])
    return Response(status_code=204)
