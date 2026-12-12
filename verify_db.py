"""Phase 2 checkpoint: counts work, and writes are refused."""
import os
import sqlite3

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

load_dotenv()
url = os.getenv("DATABASE_URL")
assert url, "DATABASE_URL is missing from .env"
assert url.startswith("sqlite:///"), "This check is for the SQLite URL"
print(f"Using: {url}")

engine = create_engine(url)
with engine.connect() as conn:
    tables = conn.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    ).scalars().all()
    print(f"\nTables ({len(tables)}): {', '.join(tables)}")

    print("\nRow counts:")
    for t in tables:
        n = conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar()
        print(f"  {t:<15} {n}")

print("\nWrite test with a read-only connection:")
db_file = url.replace("sqlite:///", "", 1)
ro_engine = create_engine(
    "sqlite://",
    creator=lambda: sqlite3.connect(f"file:{db_file}?mode=ro", uri=True),
)
try:
    with ro_engine.connect() as conn:
        conn.execute(text("INSERT INTO Genre (GenreId, Name) VALUES (9999, 'Test')"))
        conn.commit()
    print("  FAIL: the write was allowed!")
except OperationalError as e:
    print(f"  OK: write refused -> {e.orig}")