from __future__ import annotations

import base64
import os
import uuid
from pathlib import Path

from cryptography.fernet import Fernet

from app.config import KEY_FILE, UPLOAD_DIR
from app.services.storage import storage


def get_fernet() -> Fernet:
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not KEY_FILE.exists():
        KEY_FILE.write_bytes(Fernet.generate_key())
        KEY_FILE.chmod(0o600)
    return Fernet(KEY_FILE.read_bytes())


def save_encrypted_upload(filename: str, kind: str, content: bytes) -> str:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    upload_id = uuid.uuid4().hex
    safe_name = Path(filename).name or f"{kind}.bin"
    path = UPLOAD_DIR / f"{upload_id}.enc"
    path.write_bytes(get_fernet().encrypt(content))
    path.chmod(0o600)
    storage.add_upload(upload_id, safe_name, kind, str(path))
    return upload_id


def load_encrypted_upload(upload_id: str) -> bytes:
    row = storage.get_upload(upload_id)
    if not row:
        raise FileNotFoundError(f"upload not found: {upload_id}")
    return get_fernet().decrypt(Path(row["path"]).read_bytes())


def b64_for_shell(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")

