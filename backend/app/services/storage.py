"""Blob storage abstraction. Local filesystem implementation; an S3/GCS implementation would expose
the same three methods. Paths are always derived server-side from (firm, client, sha256) — never from
user-supplied filenames — so a filename can't escape its tenant directory."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ..config import get_settings


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root

    def original_key(self, firm_id: str, client_id: str, sha256: str, ext: str) -> str:
        return f"{firm_id}/{client_id}/{sha256}{ext}"

    def put(self, key: str, data: bytes) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():  # content-addressed: identical bytes already stored
            return
        fd, tmp = tempfile.mkstemp(dir=path.parent)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)  # atomic publish

    def path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("invalid storage key")
        return p

    def read(self, key: str) -> bytes:
        return self.path(key).read_bytes()

    def delete(self, key: str) -> None:
        try:
            self.path(key).unlink()
        except FileNotFoundError:
            pass


def get_storage() -> LocalStorage:
    return LocalStorage(get_settings().files_dir)


def page_image_path(document_id: str, page_number: int) -> Path:
    d = get_settings().pages_dir / document_id
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{page_number}.webp"
