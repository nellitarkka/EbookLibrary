import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.environ.get("SHELF_DATABASE_URL", "postgresql://shelf:shelf@localhost:5432/shelf")
DATA_DIR = Path(os.environ.get("SHELF_DATA_DIR", ROOT / "data"))        # downloaded datasets
STORAGE_DIR = Path(os.environ.get("SHELF_STORAGE_DIR", ROOT / "storage"))  # uploaded ebook files
MIGRATIONS_DIR = ROOT / "db" / "migrations"
HTTP_USER_AGENT = "shelf-library/0.1 (self-hosted ebook library)"
