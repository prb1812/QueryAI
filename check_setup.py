import importlib
import os
import sys

print(f"Python {sys.version.split()[0]}")
assert sys.version_info >= (3, 10), "Need Python 3.10+"

modules = ["streamlit", "sqlalchemy", "sqlglot", "pandas",
           "dotenv", "groq", "google.genai", "psycopg2", "pymysql"]

failed = []
for m in modules:
    try:
        importlib.import_module(m)
        print(f"  OK   {m}")
    except ImportError as e:
        print(f"  FAIL {m}: {e}")
        failed.append(m)

from dotenv import load_dotenv
load_dotenv()
for key in ["GROQ_API_KEY", "GEMINI_API_KEY"]:
    status = "found" if os.getenv(key) else "MISSING"
    print(f"  {key}: {status}")

if not failed:
    print("All good!")