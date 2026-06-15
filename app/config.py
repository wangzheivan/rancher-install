from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("RANCHER_INSTALL_DATA_DIR", "data"))
DB_PATH = DATA_DIR / "installer.sqlite3"
UPLOAD_DIR = DATA_DIR / "uploads"
KEY_FILE = DATA_DIR / "secret.key"

GITHUB_RELEASES_API = "https://api.github.com/repos/rancher/rancher/releases"
GITHUB_RELEASE_API = "https://api.github.com/repos/rancher/rancher/releases/tags/{tag}"
