"""Database engine, schema reader and schema pruning."""
import re
from functools import lru_cache

from sqlalchemy import create_engine, inspect

from config import DATABASE_URL, MAX_SCHEMA_TABLES

# Words in a question that say nothing about which table is needed.
STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "by", "for", "to", "from", "with",
    "and", "or", "is", "are", "was", "were", "be", "do", "does", "did", "has",
    "have", "had", "me", "my", "i", "we", "you", "it", "its", "that", "this",
    "show", "list", "give", "get", "find", "display", "tell", "what", "which",
    "who", "whom", "whose", "when", "where", "how", "many", "much", "all", "each",
    "per", "top", "most", "least", "highest", "lowest", "number", "count",
    "average", "than", "more", "less", "there", "their", "them",
}
# Column-name pieces too common to be a useful signal.
GENERIC_COLUMN_WORDS = {"id", "name", "at"}


# ---------- Engine ----------

@lru_cache(maxsize=1)
def get_engine(url: str = DATABASE_URL):
    """Create the engine once and reuse it (pooled, with stale-connection check)."""
    return create_engine(url, pool_pre_ping=True)


def get_dialect(engine) -> str:
    """Return 'sqlite', 'postgresql' or 'mysql' (used by the prompt and SQLGlot)."""
    return engine.dialect.name


# ---------- Reading the schema ----------

def _type_name(sql_type) -> str:
    """Short, lowercase type name such as 'integer' or 'nvarchar'."""
    try:
        return str(sql_type).split("(")[0].strip().lower() or "unknown"
    except Exception:
        return type(sql_type).__name__.lower()


def read_schema(engine) -> dict:
    """Return {table: {"columns": [...], "fks": [...]}} for every table."""
    insp = inspect(engine)
    schema = {}
    for table in insp.get_table_names():
        pk_cols = set(insp.get_pk_constraint(table).get("constrained_columns") or [])
        columns = [
            {"name": c["name"], "type": _type_name(c["type"]), "pk": c["name"] in pk_cols}
            for c in insp.get_columns(table)
        ]
        fks = []
        for fk in insp.get_foreign_keys(table):
            for col, ref_col in zip(fk["constrained_columns"], fk["referred_columns"]):
                fks.append({"column": col, "ref_table": fk["referred_table"], "ref_column": ref_col})
        schema[table] = {"columns": columns, "fks": fks}
    return schema


# ---------- Formatting for the prompt ----------

def format_schema(schema: dict) -> str:
    """One compact line per table, e.g. Invoice(InvoiceId integer PK, CustomerId integer -> Customer.CustomerId)."""
    lines = []
    for table, info in schema.items():
        fk_map = {
            fk["column"]: f"{fk['ref_table']}.{fk['ref_column']}"
            for fk in info["fks"]
            if fk["ref_table"] in schema  # only point to tables the LLM can see
        }
        parts = []
        for col in info["columns"]:
            text = f"{col['name']} {col['type']}"
            if col["pk"]:
                text += " PK"
            if col["name"] in fk_map:
                text += f" -> {fk_map[col['name']]}"
            parts.append(text)
        lines.append(f"{table}({', '.join(parts)})")
    return "\n".join(lines)


# ---------- Pruning big schemas ----------

def _stem(word: str) -> str:
    """Very small plural remover so 'customers' matches 'Customer'."""
    if len(word) <= 3:
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("sses", "xes", "zes", "ches", "shes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text: str) -> list:
    """Split 'InvoiceLine', 'invoice_line' or 'Which customers?' into stemmed lowercase words."""
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", text)
    return [_stem(w.lower()) for w in words]


def _question_words(question: str) -> set:
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", question.lower()) if w not in STOPWORDS}


def _score_table(table: str, info: dict, q_words: set) -> float:
    """3 points per table-name word in the question, 1 per distinct column word,
    plus up to 1 bonus point when the whole table name is covered."""
    name_words = _tokens(table)
    name_hits = len(set(name_words) & q_words)
    coverage = name_hits / len(name_words) if name_words else 0
    col_words = set()
    for col in info["columns"]:
        col_words.update(_tokens(col["name"]))
    col_words -= GENERIC_COLUMN_WORDS
    return 3 * name_hits + len(col_words & q_words) + coverage


def _neighbours(schema: dict) -> dict:
    """Undirected foreign-key graph: table -> set of directly linked tables."""
    graph: dict = {t: set() for t in schema}
    for table, info in schema.items():
        for fk in info["fks"]:
            ref = fk["ref_table"]
            if ref in schema and ref != table:
                graph[table].add(ref)
                graph[ref].add(table)
    return graph


def prune_schema(schema: dict, question: str, max_tables: int = MAX_SCHEMA_TABLES, max_seeds: int = 4) -> dict:
    """Keep only the tables relevant to the question (plus foreign-key neighbours)."""
    if len(schema) <= max_tables:
        return schema

    q_words = _question_words(question)
    scores = {t: _score_table(t, info, q_words) for t, info in schema.items()}
    graph = _neighbours(schema)

    ranked = sorted(schema, key=lambda t: (-scores[t], t))
    seeds = [t for t in ranked if scores[t] > 0][:max_seeds]

    if not seeds:  # nothing matched: fall back to the most connected tables
        by_links = sorted(schema, key=lambda t: (-len(graph[t]), t))
        return {t: schema[t] for t in by_links[:max_tables]}

    chosen = list(seeds)
    candidate_set = {n for s in seeds for n in graph[s]} - set(seeds)
    candidates = sorted(
        candidate_set,
        key=lambda t: (-scores[t], -len(graph[t] & set(seeds)), t),
    )
    for table in candidates:
        if len(chosen) >= max_tables:
            break
        chosen.append(table)

    return {t: schema[t] for t in chosen}


# ---------- One call for the rest of the app ----------

def schema_for_question(engine, question: str) -> str:
    """Read, prune and format the schema for one question."""
    return format_schema(prune_schema(read_schema(engine), question))