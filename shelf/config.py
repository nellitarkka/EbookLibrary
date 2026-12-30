import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Load KEY=value lines from a local, git-ignored .env file (real environment variables win).
_env_file = ROOT / ".env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

DATABASE_URL = os.environ.get("SHELF_DATABASE_URL", "postgresql://shelf:shelf@localhost:5432/shelf")
DATA_DIR = Path(os.environ.get("SHELF_DATA_DIR", ROOT / "data"))        # downloaded datasets
STORAGE_DIR = Path(os.environ.get("SHELF_STORAGE_DIR", ROOT / "storage"))  # uploaded ebook files
MIGRATIONS_DIR = ROOT / "db" / "migrations"
HTTP_USER_AGENT = "shelf-library/0.1 (self-hosted ebook library)"
