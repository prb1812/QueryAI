"""Phase 3 checkpoint: schema printing and pruning."""
import os
import tempfile

from sqlalchemy import create_engine, text

from database import format_schema, get_dialect, get_engine, prune_schema, read_schema


def build_big_db(path: str):
    """Make a throwaway SQLite database with 57 tables for the pruning test."""
    links = {  # child: parents
        "orders": ["customers"], "order_items": ["orders", "products"],
        "products": ["product_categories", "suppliers"], "inventory": ["products", "warehouses"],
        "shipments": ["orders", "warehouses"], "invoices": ["customers", "orders"],
        "payments": ["invoices"], "refunds": ["payments"], "salaries": ["employees"],
        "employees": ["departments", "offices"], "timesheets": ["employees", "projects"],
        "leave_requests": ["employees"], "project_tasks": ["projects"],
        "support_tickets": ["customers"], "ticket_messages": ["support_tickets"],
        "subscribers": ["customers"], "campaign_clicks": ["campaigns", "subscribers"],
        "coupon_redemptions": ["coupons", "orders"], "reviews": ["products", "customers"],
        "carts": ["customers"], "cart_items": ["carts", "products"],
        "addresses": ["customers", "countries"], "regions": ["countries"],
        "purchase_orders": ["vendors"], "purchase_order_lines": ["purchase_orders", "products"],
        "maintenance_logs": ["assets"], "user_accounts": ["roles"], "sessions": ["user_accounts"],
        "api_keys": ["user_accounts"], "notifications": ["user_accounts"],
    }
    singles = [
        "suppliers", "warehouses", "product_categories", "departments", "offices", "projects",
        "campaigns", "coupons", "countries", "vendors", "assets", "roles", "permissions",
        "currencies", "tax_rates", "contracts", "knowledge_articles", "newsletters",
        "audit_logs", "settings", "task_comments",
    ]
    eng = create_engine(f"sqlite:///{path}")
    with eng.begin() as conn:
        for t in set(singles) | set(links) | {p for ps in links.values() for p in ps}:
            fk_cols = "".join(f", {p}_id INTEGER REFERENCES {p}(id)" for p in links.get(t, []))
            conn.execute(text(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, name TEXT, created_at TEXT{fk_cols})"))
    return eng


# 1) The real database
engine = get_engine()
print(f"Dialect: {get_dialect(engine)}\n")
schema = read_schema(engine)
print(f"=== Full schema ({len(schema)} tables) ===")
print(format_schema(schema))

# 2) Pruning on the real database, forced small so you can see it work
print("\n=== Pruning demo on your database (max_tables=4) ===")
for q in ["Which customers spent the most money?", "List all albums by artist", "hello world"]:
    kept = prune_schema(schema, q, max_tables=4)
    print(f"{q!r}\n  -> {list(kept)}")

# 3) Pruning on a 50+ table database
with tempfile.TemporaryDirectory() as tmp:
    big_engine = build_big_db(os.path.join(tmp, "big.db"))
    big = read_schema(big_engine)
    print(f"\n=== Big test database: {len(big)} tables, max_tables=12 ===")
    for q in ["Which customers placed the most orders?",
              "Total payments per invoice",
              "Average salary by department",
              "hello world"]:
        kept = prune_schema(big, q)
        print(f"{q!r}\n  -> {len(kept)} tables: {list(kept)}")
    big_engine.dispose()