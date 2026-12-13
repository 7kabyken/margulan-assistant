import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.repositories.documents import CorpusSource, NewDocument

_ID = re.compile(r"KB-[0-9]{3,}")
_HASH = re.compile(r"[a-f0-9]{64}")
_HOSTS = {"national": {"adilet.zan.kz", "old.adilet.zan.kz", "zan.gov.kz", "law.gov.kz"},
          "university": {"ppu.edu.kz", "www.ppu.edu.kz"}}


class AdmissionError(ValueError):
    pass


@dataclass(frozen=True)
class AdmittedDocument:
    source: CorpusSource
    document: NewDocument
    digest: str
    content: bytes


class AdmissionGuard:
    def __init__(self, root: Path, max_bytes: int):
        self.root = root.resolve()
        self.registry = self.root / "data" / "sources.json"
        self.max_bytes = max_bytes

    def _load(self) -> tuple[dict, dict[str, dict]]:
        try:
            registry = json.loads(self.registry.read_text(encoding="utf-8"))
            rows = registry["sources"]
            if not isinstance(rows, list):
                raise ValueError
            entries = {}
            for row in rows:
                source_id = row["id"]
                if not _ID.fullmatch(source_id) or source_id in entries:
                    raise ValueError
                entries[source_id] = row
        except (OSError, TypeError, ValueError, KeyError):
            raise AdmissionError("invalid_registry") from None
        return registry, entries

    @staticmethod
    def _metadata(row: dict) -> tuple[CorpusSource, NewDocument, PurePosixPath]:
        if (row.get("status") != "approved" or row.get("processing_authorized") is not True
                or row.get("excerpt_display_authorized") is not True or row.get("temporal_status") == "archived"
                or any(row.get(flag) for flag in ("confidential", "contains_personal_data", "copy_restricted"))):
            raise AdmissionError("source_not_approved")
        try:
            scope = row["source_scope"]
            url = urlsplit(row["url"])
            basis = row["processing_basis"]
            path = PurePosixPath(row["local_path"])
            digest = row["sha256"]
            if (
                scope not in _HOSTS or url.scheme != "https" or url.hostname not in _HOSTS[scope]
                or url.username or url.password or url.port not in (None, 443)
                or not isinstance(basis, dict) or not basis.get("type") or not basis.get("law") or not basis.get("url")
                or type(row.get("share_original")) is not bool or not _HASH.fullmatch(digest)
                or path.parts[:2] not in (("data", "raw"), ("data", "briefs")) or ".." in path.parts
                or "\\" in str(path) or ":" in str(path) or path.suffix.lower() != f".{row['local_format']}"
                or not path.name.startswith(row["id"] + "_")
            ):
                raise ValueError
            checked = row.get("temporal_checked_on")
            document = NewDocument(
                title=row["title"], original_filename=path.name, format=row["local_format"],
                category=row["category"], language="ru", processing_authorized=True,
                source_url=row["url"], share_original=row["share_original"],
                version=row.get("revision_date") or row.get("version") or row.get("academic_year"),
                valid_from=row.get("valid_from"), valid_until=row.get("valid_until"),
                temporal_status=row["temporal_status"],
                temporal_checked_at=datetime.combine(date.fromisoformat(checked), time(), UTC) if checked else None,
            )
        except (TypeError, ValueError, KeyError, ValidationError):
            raise AdmissionError("invalid_source_metadata") from None
        today = datetime.now(UTC).date()
        if (document.valid_from and document.valid_from > today) or (document.valid_until and document.valid_until < today):
            raise AdmissionError("source_outside_validity")
        provenance = {key: value for key, value in row.items() if key != "indexed"}
        return CorpusSource(row["id"], scope, provenance), document, path

    def approvals(self) -> dict[str, CorpusSource]:
        _, entries = self._load()
        approved = {}
        for source_id, row in entries.items():
            try:
                source, _, _ = self._metadata(row)
            except AdmissionError:
                continue
            approved[source_id] = source
        return approved

    def for_digest(self, digest: str) -> tuple[CorpusSource, NewDocument]:
        _, entries = self._load()
        matches = [row for row in entries.values() if row.get("sha256") == digest]
        if len(matches) != 1:
            raise AdmissionError("source_not_approved")
        source, document, _ = self._metadata(matches[0])
        return source, document

    def admit(self, source_id: str) -> AdmittedDocument:
        _, entries = self._load()
        if source_id not in entries:
            raise AdmissionError("unknown_source")
        row = entries[source_id]
        source, document, relative = self._metadata(row)
        source_file = self.root.joinpath(*relative.parts)
        try:
            path = source_file.resolve(strict=True)
            if path != source_file or not path.is_file():
                raise AdmissionError("unsafe_source_path")
            with path.open("rb") as stream:
                content = stream.read(self.max_bytes + 1)
        except OSError:
            raise AdmissionError("source_file_unavailable") from None
        if not content or len(content) > self.max_bytes:
            raise AdmissionError("invalid_source_size")
        digest = sha256(content).hexdigest()
        if digest != row["sha256"]:
            raise AdmissionError("source_hash_mismatch")
        return AdmittedDocument(source, document, digest, content)

    def _current_entry(self, source: CorpusSource) -> tuple[dict, dict]:
        registry, entries = self._load()
        current = entries.get(source.source_id)
        if current is None or {k: v for k, v in current.items() if k != "indexed"} != source.provenance:
            raise AdmissionError("registry_changed_during_ingestion")
        self._metadata(current)
        return registry, current

    def confirm(self, source: CorpusSource) -> None:
        self._current_entry(source)

    def mark_indexed(self, source: CorpusSource) -> None:
        registry, current = self._current_entry(source)
        if current.get("indexed") is True:
            return
        current["indexed"] = True
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=self.registry.parent,
                                    delete=False) as file:
                temporary = Path(file.name)
                file.write(json.dumps(registry, ensure_ascii=False, indent=2) + "\n")
            temporary.replace(self.registry)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
