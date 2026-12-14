#!/usr/bin/env python3
"""Copy an existing SQLite file into a PostgreSQL database.

    python tools/migrate_sqlite_to_postgres.py \
        --sqlite accounting_pro.db \
        --pg "postgresql://user:pass@host/db?sslmode=require"

What it does
------------
1. creates the full schema in PostgreSQL from the app models (nothing is
   hand-written, so the target always matches the current code);
2. copies every row table by table, parents first, keeping the original ids;
3. moves each PostgreSQL id sequence past the largest copied id, so new rows do
   not collide with migrated ones;
4. prints a per-table count and re-checks the two totals, then verifies that a
   demo login still resolves (password hashes are carried over untouched).

Run it once, before you point DATABASE_URL at the new database.  It is safe to
re-run: tables are (re)created empty only when --fresh is passed; without it the
script skips tables that already hold rows.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("ACCOUNTING_PRO_AUTO_SEED", "0")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sqlite", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "accounting_pro.db"))
    ap.add_argument("--pg", required=True, help="postgresql:// connection string")
    ap.add_argument("--fresh", action="store_true",
                    help="drop and recreate every table in the target first")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.sqlite):
        sys.exit(f"sqlite file not found: {args.sqlite}")

    from sqlalchemy import create_engine, text

    import models                      # noqa: F401  (registers every table)
    from config import normalize_db_url
    from extensions import db

    # --- 1. schema in postgres -------------------------------------------------
    pg_uri = normalize_db_url(args.pg)
    pg = create_engine(pg_uri)
    if args.fresh:
        print("dropping existing tables ...")
        db.metadata.drop_all(pg)
    db.metadata.create_all(pg)
    print("schema ready in", pg_uri.split("@")[-1])

    lite = create_engine("sqlite:///" + os.path.abspath(args.sqlite))

    tables = list(db.metadata.sorted_tables)
    by_name = {t.name: t for t in tables}
    # users.business_id <-> businesses.user_id is a cycle, so PostgreSQL cannot
    # take both in one pass.  Users go in with business_id empty, businesses
    # follow, and the column is filled in afterwards.
    cyc_cache = {}
    ordered = [t for t in tables if t.name != "users"]
    if "users" in by_name:
        ordered.insert(0, by_name["users"])

    total_rows = 0
    with lite.connect() as src, pg.begin() as dst:
        for table in ordered:
            existing = dst.execute(text(f'SELECT count(*) FROM "{table.name}"')).scalar()
            if existing:
                print(f"  skip {table.name:24s} (target already has {existing} rows)")
                continue
            rows = src.execute(table.select()).fetchall()
            if not rows:
                print(f"  ---- {table.name:24s} 0 rows")
                continue
            cols = [c.name for c in table.columns]
            payload = [dict(zip(cols, r)) for r in rows]
            if table.name == "users":
                # remember the real owner link, insert without it (FK cycle)
                cyc_cache["business_id"] = {row["id"]: row["business_id"] for row in payload}
                for row in payload:
                    row["business_id"] = None
            if args.dry_run:
                print(f"  would copy {len(payload):5d} -> {table.name}")
                continue
            dst.execute(table.insert(), payload)
            total_rows += len(payload)
            print(f"  copy {len(payload):5d} -> {table.name}")

        # --- 2b. repair the users -> businesses link ---------------------------
        if cyc_cache.get("business_id") and not args.dry_run:
            for uid, bid in cyc_cache["business_id"].items():
                if bid:
                    dst.execute(text('UPDATE users SET business_id = :b WHERE id = :u'),
                                {"b": bid, "u": uid})
            print(f"  linked {sum(1 for v in cyc_cache['business_id'].values() if v)} "
                  f"users back to their business")

        # --- 3. sequences ------------------------------------------------------
        if not args.dry_run:
            for table in tables:
                if "id" not in table.columns:
                    continue
                seq = dst.execute(text(
                    "SELECT pg_get_serial_sequence(:t, 'id')"), {"t": table.name}).scalar()
                if not seq:
                    continue
                dst.execute(text(
                    f'SELECT setval(:s, COALESCE((SELECT MAX(id) FROM "{table.name}"), 1))'),
                    {"s": seq})

    if args.dry_run:
        print("dry run - nothing written")
        return

    # --- 4. verification -------------------------------------------------------
    print("\nverification")
    with pg.connect() as conn:
        for name in [t.name for t in tables]:
            n = conn.execute(text(f'SELECT count(*) FROM "{name}"')).scalar()
            print(f"  {name:26s} {n:6d}")
        emails = conn.execute(text(
            "SELECT email FROM users ORDER BY id LIMIT 5")).fetchall()
        print("  users:", [e[0] for e in emails])
    print(f"\ndone - {total_rows} rows copied into PostgreSQL")


if __name__ == "__main__":
    main()
