"""SQL safety checks. The LLM's output is untrusted: parse it, check it, then rewrite it."""
import logging
from collections.abc import Iterable
from typing import NamedTuple

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

import config

logging.getLogger("sqlglot").setLevel(logging.ERROR)  # hide "unsupported syntax" warnings


class ValidationError(Exception):
    """The SQL was rejected. The message is safe to show to the user."""


class ValidationResult(NamedTuple):
    sql: str  # the SQL to execute (re-generated from the parsed tree)
    notes: list[str]  # what the validator changed, e.g. ["Added LIMIT 500"]


SQLGLOT_DIALECTS = {"sqlite": "sqlite", "postgresql": "postgres", "mysql": "mysql"}
MAX_SQL_CHARS = 10_000
ALLOWED_SCHEMAS = {"main", "public"}  # the default schema of SQLite / PostgreSQL

# The root of the query must be one of these (WITH ... SELECT is a Select with a CTE).
ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)

# If any of these appears ANYWHERE in the tree (even inside a CTE or subquery), reject.
_FORBIDDEN_NAMES = [
    "Insert", "Update", "Delete", "Merge", "Copy", "LoadData",  # change data
    "Drop", "Alter", "Create", "TruncateTable", "Refresh", "Install",  # change structure
    "Command", "Pragma", "Set", "Use", "Attach", "Detach", "Declare", "Execute",  # admin / unknown
    "Transaction", "Commit", "Rollback", "Grant", "Kill", "Analyze", "Export",
    "Show", "Describe", "Summarize",
    "Into",  # SELECT ... INTO creates a table
    "Lock",  # SELECT ... FOR UPDATE
]
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, name) for name in _FORBIDDEN_NAMES if hasattr(exp, name)
)

# Functions that read files, run other SQL, sleep, or can exhaust memory. Best effort only:
# the read-only database user and the statement timeout are the real protection.
DENIED_FUNCTIONS = {
    "pg_sleep", "pg_sleep_for", "pg_sleep_until", "sleep", "benchmark",
    "load_file", "load_extension", "readfile", "writefile", "edit", "fts3_tokenizer",
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "lo_import", "lo_export", "lo_get", "dblink", "dblink_exec", "dblink_connect",
    "query_to_xml", "query_to_xml_and_xmlschema", "table_to_xml", "database_to_xml",
    "schema_to_xml", "cursor_to_xml",
    "set_config", "pg_terminate_backend", "pg_cancel_backend", "pg_advisory_lock", "pg_reload_conf",
    "sys_exec", "sys_eval", "xp_cmdshell", "openrowset", "openquery",
    "generate_series", "exploding_generate_series", "zeroblob", "randomblob", "repeat",
}
_DENIED_NORMALIZED = {name.replace("_", "") for name in DENIED_FUNCTIONS}


def _parse_single(sql: str, read: str) -> exp.Expression:
    """Parse and require exactly one statement whose root is a SELECT-like query."""
    try:
        statements = [s for s in sqlglot.parse(sql, read=read) if s is not None]
    except (SqlglotError, RecursionError):
        raise ValidationError("The query could not be parsed as valid SQL.") from None
    if not statements:
        raise ValidationError("The query is empty.")
    if len(statements) > 1:
        raise ValidationError("Only a single statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, ALLOWED_ROOTS):
        kind = type(tree).__name__.upper()
        raise ValidationError(f"Only SELECT queries are allowed (this looks like: {kind}).")
    return tree


def _check_tree(tree: exp.Expression, allowed_tables: set[str]) -> None:
    # 1. No write / admin / structure nodes anywhere in the tree.
    for node in tree.find_all(*FORBIDDEN_NODES):
        raise ValidationError(f"{type(node).__name__.upper()} operations are not allowed.")

    # 2. No dangerous functions.
    for func in tree.find_all(exp.Func):
        # SQLGlot may rename a function internally, so check every name it could go by.
        names = {func.sql_name(), type(func).__name__}
        if isinstance(func, exp.Anonymous):
            names.add(func.name)
        for name in names:
            if name.replace("_", "").lower() in _DENIED_NORMALIZED:
                shown = func.name if isinstance(func, exp.Anonymous) else func.sql_name()
                shown = shown.lower().replace("exploding_", "")
                raise ValidationError(f"The function {shown}() is not allowed.")

    # 3. Every table must exist in the real schema (blocks invented and system tables).
    cte_names = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise ValidationError("Table-valued functions are not allowed.")
        if table.catalog or (table.db and table.db.lower() not in ALLOWED_SCHEMAS):
            raise ValidationError(f"Tables from other schemas are not allowed: {table.sql()}")
        name = table.name.lower()
        if not table.db and name in cte_names:
            continue  # a name defined by the query's own WITH clause
        if name not in allowed_tables:
            raise ValidationError(f"Unknown or restricted table: {table.name}")


def _apply_limit(tree: exp.Expression, max_rows: int) -> str | None:
    """Add a LIMIT, or reduce a bigger one. Returns a note if something changed."""
    existing = tree.args.get("limit")
    if existing is None:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
        return f"Added LIMIT {max_rows}"

    count = None
    if isinstance(existing, exp.Limit):
        count = existing.args.get("expression")
    elif isinstance(existing, exp.Fetch):
        count = existing.args.get("count")
    if isinstance(count, exp.Literal) and count.is_int and int(count.name) <= max_rows:
        return None  # already small enough

    tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
    return f"Reduced LIMIT to {max_rows}"


def validate_sql(
    sql: str,
    allowed_tables: Iterable[str],
    dialect: str,
    max_rows: int | None = None,
) -> ValidationResult:
    """Return safe SQL to execute, or raise ValidationError."""
    read = SQLGLOT_DIALECTS.get(dialect)
    if read is None:
        raise ValueError(f"Unsupported dialect: {dialect}")
    max_rows = max_rows or config.MAX_ROWS
    allowed = {t.lower() for t in allowed_tables}

    if not isinstance(sql, str) or not sql.strip():
        raise ValidationError("The query is empty.")
    if len(sql) > MAX_SQL_CHARS:
        raise ValidationError(f"The query is too long (limit {MAX_SQL_CHARS} characters).")

    tree = _parse_single(sql, read)
    _check_tree(tree, allowed)

    notes = []
    note = _apply_limit(tree, max_rows)
    if note:
        notes.append(note)

    # Execute what we generated from the tree, not the original text. Comments are dropped,
    # so tricks hidden in comments (such as MySQL's /*! ... */) can never reach the database.
    safe_sql = tree.sql(dialect=read, comments=False)

    # Defence in depth: the rewritten SQL must itself pass the same checks.
    _check_tree(_parse_single(safe_sql, read), allowed)
    return ValidationResult(safe_sql, notes)