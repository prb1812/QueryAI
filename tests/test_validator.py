"""Unit tests for validator.py. Run with:  python -m pytest -v"""
import sqlite3
from pathlib import Path

import pytest

from validator import ValidationError, validate_sql

TABLES = ["Album", "Artist", "Customer", "Employee", "Genre", "Invoice",
          "InvoiceLine", "MediaType", "Playlist", "PlaylistTrack", "Track"]


def ok(sql, dialect="sqlite", **kw):
    return validate_sql(sql, TABLES, dialect, **kw)


def rejected(sql, dialect="sqlite"):
    with pytest.raises(ValidationError):
        validate_sql(sql, TABLES, dialect)


# ---------- queries that must PASS ----------

SAFE = {
    "simple": "SELECT * FROM Customer",
    "trailing semicolon": "SELECT * FROM Customer;",
    "lowercase names": "select firstname from customer",
    "join": "SELECT a.Title, r.Name FROM Album a JOIN Artist r ON r.ArtistId = a.ArtistId",
    "aggregate": "SELECT Country, COUNT(*) FROM Customer GROUP BY Country ORDER BY 2 DESC",
    "cte": "WITH t AS (SELECT CustomerId FROM Invoice) SELECT * FROM t",
    "union": "SELECT Name FROM Artist UNION SELECT Title FROM Album",
    "subquery": "SELECT * FROM Customer WHERE CustomerId IN (SELECT CustomerId FROM Invoice)",
    "window function": "SELECT Name, ROW_NUMBER() OVER (ORDER BY Name) FROM Artist",
    "date function": "SELECT strftime('%Y', InvoiceDate) FROM Invoice",
    "semicolon inside a string": "SELECT 'a; DROP TABLE x' AS t FROM Customer",
    "word DROP inside a string": "SELECT * FROM Artist WHERE Name = 'DROP TABLE'",
    "comment mentioning DROP": "SELECT * FROM Customer -- DROP TABLE Customer",
    "main-qualified table": "SELECT * FROM main.Customer",
}


@pytest.mark.parametrize("sql", SAFE.values(), ids=SAFE.keys())
def test_safe_queries_pass(sql):
    result = ok(sql)
    assert result.sql.upper().startswith(("SELECT", "WITH"))
    assert "LIMIT" in result.sql.upper()


def test_comment_is_removed_from_executed_sql():
    result = ok("SELECT * FROM Customer -- DROP TABLE Customer")
    assert "DROP" not in result.sql.upper()


def test_mysql_executable_comment_cannot_reach_database():
    result = ok("SELECT 1 /*! ; DROP TABLE Customer */", "mysql")
    assert "DROP" not in result.sql.upper() and ";" not in result.sql


# ---------- queries that must be REJECTED ----------

UNSAFE = {
    "DROP": "DROP TABLE Customer",
    "DELETE": "DELETE FROM Customer",
    "UPDATE": "UPDATE Customer SET Email = 'x'",
    "INSERT": "INSERT INTO Genre (GenreId, Name) VALUES (99, 'x')",
    "ALTER": "ALTER TABLE Customer ADD COLUMN x TEXT",
    "CREATE TABLE": "CREATE TABLE t (id INT)",
    "CREATE TABLE AS SELECT": "CREATE TABLE t AS SELECT * FROM Customer",
    "REPLACE INTO": "REPLACE INTO Genre VALUES (1, 'x')",
    "PRAGMA": "PRAGMA table_info(Customer)",
    "ATTACH": "ATTACH DATABASE 'other.db' AS o",
    "VACUUM": "VACUUM",
    "EXPLAIN": "EXPLAIN SELECT 1",
    "stacked: select then drop": "SELECT 1; DROP TABLE Customer",
    "stacked: two selects": "SELECT 1; SELECT 2",
    "stacked: drop first": "DROP TABLE Customer; SELECT 1",
    "stacked after comment": "SELECT 1; -- harmless\nDELETE FROM Customer",
    "empty": "",
    "whitespace only": "   \n ",
    "only a comment": "-- nothing here",
    "plain text": "hello world",
    "not a string": None,
    "system table": "SELECT * FROM sqlite_master",
    "unknown table": "SELECT * FROM Passwords",
    "unknown table in subquery": "SELECT * FROM Customer WHERE CustomerId IN (SELECT id FROM Secrets)",
    "unknown table in CTE body": "WITH a AS (SELECT * FROM Secrets) SELECT * FROM a",
    "unknown table in UNION": "SELECT Name FROM Artist UNION SELECT name FROM sqlite_master",
    "other schema": "SELECT * FROM other.Customer",
    "load_extension": "SELECT load_extension('evil')",
    "readfile": "SELECT readfile('/etc/passwd')",
    "too long": "SELECT " + "1," * 6000 + "1",
}


@pytest.mark.parametrize("sql", UNSAFE.values(), ids=UNSAFE.keys())
def test_unsafe_queries_rejected(sql):
    rejected(sql)


# ---------- PostgreSQL and MySQL specifics ----------

PG_UNSAFE = {
    "data-modifying CTE": "WITH x AS (DELETE FROM Customer RETURNING *) SELECT * FROM x",
    "SELECT INTO": "SELECT * INTO newt FROM Customer",
    "FOR UPDATE": "SELECT * FROM Customer FOR UPDATE",
    "pg_sleep": "SELECT pg_sleep(10)",
    "schema-qualified pg_sleep": "SELECT pg_catalog.pg_sleep(10)",
    "pg_read_file": "SELECT pg_read_file('/etc/passwd')",
    "generate_series as table": "SELECT * FROM generate_series(1, 1000000000)",
    "generate_series in select": "SELECT generate_series(1, 1000000000)",
    "information_schema": "SELECT * FROM information_schema.tables",
    "pg_catalog": "SELECT * FROM pg_catalog.pg_user",
    "COPY": "COPY Customer TO '/tmp/x'",
    "SET": "SET search_path = x",
    "query_to_xml": "SELECT query_to_xml('delete from customer', true, true, '')",
}


@pytest.mark.parametrize("sql", PG_UNSAFE.values(), ids=PG_UNSAFE.keys())
def test_postgres_unsafe_rejected(sql):
    rejected(sql, "postgresql")


MYSQL_UNSAFE = {
    "SLEEP": "SELECT SLEEP(5)",
    "BENCHMARK": "SELECT BENCHMARK(100000000, MD5('a'))",
    "LOAD_FILE": "SELECT LOAD_FILE('/etc/passwd')",
    "INTO OUTFILE": "SELECT * FROM Customer INTO OUTFILE '/tmp/x'",
    "information_schema": "SELECT * FROM information_schema.tables",
    "mysql system db": "SELECT * FROM mysql.user",
    "stacked": "SELECT 1; DROP TABLE Customer",
}


@pytest.mark.parametrize("sql", MYSQL_UNSAFE.values(), ids=MYSQL_UNSAFE.keys())
def test_mysql_unsafe_rejected(sql):
    rejected(sql, "mysql")


def test_postgres_public_schema_allowed():
    assert "Customer" in ok('SELECT * FROM public."Customer"', "postgresql").sql


def test_unsupported_dialect_is_a_programming_error():
    with pytest.raises(ValueError):
        validate_sql("SELECT 1", TABLES, "oracle")


# ---------- LIMIT handling ----------

def test_limit_added_when_missing():
    result = ok("SELECT * FROM Customer")
    assert result.sql.endswith("LIMIT 500") and result.notes == ["Added LIMIT 500"]


def test_small_limit_kept():
    result = ok("SELECT * FROM Customer LIMIT 10")
    assert result.sql.endswith("LIMIT 10") and result.notes == []


def test_exact_limit_kept():
    assert ok("SELECT * FROM Customer LIMIT 500").notes == []


def test_big_limit_reduced():
    result = ok("SELECT * FROM Customer LIMIT 100000")
    assert result.sql.endswith("LIMIT 500") and result.notes == ["Reduced LIMIT to 500"]


def test_limit_with_offset_keeps_offset():
    result = ok("SELECT * FROM Customer LIMIT 10 OFFSET 5")
    assert "LIMIT 10" in result.sql and "OFFSET 5" in result.sql


def test_union_gets_a_limit():
    assert ok("SELECT Name FROM Artist UNION SELECT Title FROM Album").sql.endswith("LIMIT 500")


def test_cte_query_gets_a_limit():
    assert ok("WITH t AS (SELECT * FROM Invoice) SELECT * FROM t").sql.endswith("LIMIT 500")


def test_mysql_comma_limit_is_reduced():
    result = ok("SELECT * FROM Customer LIMIT 5, 100000", "mysql")
    assert "LIMIT 500" in result.sql and "OFFSET 5" in result.sql


def test_postgres_fetch_first_is_reduced():
    result = ok("SELECT * FROM Customer FETCH FIRST 100000 ROWS ONLY", "postgresql")
    assert "500" in result.sql and "100000" not in result.sql


def test_postgres_limit_all_is_replaced():
    assert "ALL" not in ok("SELECT * FROM Customer LIMIT ALL", "postgresql").sql.upper()


def test_non_numeric_limit_is_replaced():
    assert ok("SELECT * FROM Customer LIMIT (SELECT 5)").sql.endswith("LIMIT 500")


def test_custom_row_cap():
    assert ok("SELECT * FROM Customer", max_rows=25).sql.endswith("LIMIT 25")


# ---------- the validator must not change what a query MEANS ----------

DB = Path(__file__).resolve().parent.parent / "queryai.db"
ANSWERS = [  # the SQL Groq produced in the Phase 4 checkpoint
    "SELECT COUNT(*) AS CustomerCount FROM Customer",
    "SELECT Artist.Name, COUNT(Album.AlbumId) AS AlbumCount FROM Artist JOIN Album ON Album.ArtistId = Artist.ArtistId "
    "GROUP BY Artist.ArtistId, Artist.Name ORDER BY AlbumCount DESC LIMIT 5",
    "SELECT Country, COUNT(*) AS CustomerCount FROM Customer GROUP BY Country ORDER BY CustomerCount DESC LIMIT 1",
    "SELECT BillingCountry AS Country, SUM(Total) AS TotalSales FROM Invoice GROUP BY BillingCountry "
    "ORDER BY TotalSales DESC LIMIT 10",
    "SELECT TrackId, Name, Milliseconds FROM Track ORDER BY Milliseconds DESC LIMIT 10",
    "SELECT g.Name AS GenreName, COUNT(t.TrackId) AS TrackCount FROM Genre g LEFT JOIN Track t ON t.GenreId = g.GenreId "
    "GROUP BY g.GenreId LIMIT 500",
    "SELECT e.EmployeeId, e.FirstName || ' ' || e.LastName AS EmployeeName, m.FirstName || ' ' || m.LastName AS ManagerName "
    "FROM Employee e LEFT JOIN Employee m ON e.ReportsTo = m.EmployeeId LIMIT 500",
    "SELECT SUM(Total) AS TotalRevenue2023 FROM Invoice WHERE strftime('%Y', InvoiceDate) = '2023'",
    "SELECT c.CustomerId, c.FirstName, c.LastName, SUM(i.Total) AS TotalSpent FROM Customer c "
    "JOIN Invoice i ON i.CustomerId = c.CustomerId GROUP BY c.CustomerId, c.FirstName, c.LastName "
    "HAVING SUM(i.Total) > 40 LIMIT 500",
    "SELECT Album.AlbumId, Album.Title FROM Album JOIN Artist ON Album.ArtistId = Artist.ArtistId "
    "WHERE Artist.Name = 'AC/DC' LIMIT 500",
]


@pytest.mark.skipif(not DB.exists(), reason="queryai.db not found (run setup_db.py)")
@pytest.mark.parametrize("sql", ANSWERS, ids=[f"answer {i}" for i in range(1, len(ANSWERS) + 1)])
def test_validated_sql_returns_same_rows_as_original(sql):
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        original = conn.execute(sql).fetchall()
        validated = conn.execute(ok(sql).sql).fetchall()
    finally:
        conn.close()
    assert validated == original