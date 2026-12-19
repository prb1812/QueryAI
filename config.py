"""Central settings. Everything else imports from here."""
import os

from dotenv import load_dotenv

load_dotenv()

# ---- Database ----
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///queryai.db")
MAX_SCHEMA_TABLES = int(os.getenv("MAX_SCHEMA_TABLES", "12"))
MAX_ROWS = int(os.getenv("MAX_ROWS", "500"))

# ---- LLM providers ----
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# Order matters: the first provider is tried first, the next ones are fallbacks.
LLM_PROVIDERS = [p.strip().lower() for p in os.getenv("LLM_PROVIDERS", "groq,gemini").split(",") if p.strip()]
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "20"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "2"))
LLM_MAX_OUTPUT_TOKENS = int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "1024"))
MAX_QUESTION_CHARS = int(os.getenv("MAX_QUESTION_CHARS", "500"))