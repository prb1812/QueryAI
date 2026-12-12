"""Create queryai.db (SQLite) from the Chinook sample database."""
import sqlite3
import urllib.request
from pathlib import Path

CHINOOK_URL = (
    "https://raw.githubusercontent.com/lerocha/chinook-database/"
    "master/ChinookDatabase/DataSources/Chinook_Sqlite.sql"
)
DB_PATH = Path("queryai.db")


def main() -> None:
    if DB_PATH.exists():
        print(f"{DB_PATH} already exists. Delete it first to rebuild.")
        return

    print("Downloading Chinook SQL script...")
    with urllib.request.urlopen(CHINOOK_URL, timeout=60) as response:
        script = response.read().decode("utf-8-sig")

    print("Building database...")
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(script)
        conn.commit()
    finally:
        conn.close()

    print(f"Done. Created {DB_PATH.resolve()}")


if __name__ == "__main__":
    main()