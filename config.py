"""Central settings. Everything else imports from here."""
import os

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///queryai.db")
MAX_SCHEMA_TABLES = int(os.getenv("MAX_SCHEMA_TABLES", "12"))