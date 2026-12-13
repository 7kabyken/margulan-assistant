import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO
from uuid import uuid4

_STORAGE_KEY = re.compile(r"[0-9a-f]{32}")


class FileTooLarge(ValueError):
    pass


@dataclass(frozen=True)
class StoredFile:
    key: str
    sha256: str
    size_bytes: int


class FileStore:
    def __init__(self, root: Path, max_bytes: int):
        self.root = root
        self.max_bytes = max_bytes

    def save(self, stream: BinaryIO, *, key: str | None = None) -> StoredFile:
        self.root.mkdir(parents=True, exist_ok=True)
        key = key or uuid4().hex
        destination = self._path(key)
        digest = sha256()
        size = 0
        temporary = None
        try:
            with NamedTemporaryFile(dir=self.root, suffix=".part", delete=False) as output:
                temporary = Path(output.name)
                while block := stream.read(min(64 * 1024, self.max_bytes - size + 1)):
                    size += len(block)
                    if size > self.max_bytes:
                        raise FileTooLarge("Document exceeds the upload limit")
                    digest.update(block)
                    output.write(block)
            if size == 0:
                raise ValueError("Document is empty")
            if destination.exists():
                with destination.open("rb") as existing:
                    if sha256(existing.read(self.max_bytes + 1)).digest() != digest.digest():
                        raise ValueError("Storage key already refers to different content")
            else:
                temporary.replace(destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return StoredFile(key=key, sha256=digest.hexdigest(), size_bytes=size)

    def open(self, key: str) -> BinaryIO:
        return self._path(key).open("rb")

    def remove(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        if not _STORAGE_KEY.fullmatch(key):
            raise ValueError("Invalid storage key")
        path = self.root / key
        if path.is_symlink():
            raise ValueError("Invalid storage path")
        return path
