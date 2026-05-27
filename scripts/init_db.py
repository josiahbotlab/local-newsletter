#!/usr/bin/env python3
"""
Database initialization script for The 559 Newsletter.
Creates the SQLite database and applies the schema.
"""

import os
import sqlite3
import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))


def get_db_path() -> Path:
    """Get the database path, expanding ~ to home directory."""
    return Path.home() / "local-newsletter" / "data" / "newsletter.db"


def get_schema_path() -> Path:
    """Get the schema file path."""
    return Path.home() / "local-newsletter" / "data" / "schema.sql"


def init_database(db_path: Path | None = None, schema_path: Path | None = None) -> None:
    """
    Initialize the database with the schema.

    Args:
        db_path: Optional custom database path
        schema_path: Optional custom schema path
    """
    db_path = db_path or get_db_path()
    schema_path = schema_path or get_schema_path()

    # Ensure directory exists
    db_path.parent.mkdir(parents=True, exist_ok=True)

    # Check if database already exists
    db_exists = db_path.exists()

    if db_exists:
        print(f"Database already exists at: {db_path}")
        response = input("Do you want to reinitialize? This will NOT delete existing data. (y/N): ")
        if response.lower() != 'y':
            print("Aborted.")
            return

    # Read schema
    if not schema_path.exists():
        print(f"Error: Schema file not found at {schema_path}")
        sys.exit(1)

    with open(schema_path, 'r') as f:
        schema_sql = f.read()

    # Connect and execute schema
    print(f"{'Updating' if db_exists else 'Creating'} database at: {db_path}")

    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()

    try:
        # Execute schema (uses IF NOT EXISTS, so safe to run multiple times)
        cursor.executescript(schema_sql)
        conn.commit()
        print("Schema applied successfully.")

        # Verify tables were created
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
        tables = cursor.fetchall()
        print(f"\nTables in database ({len(tables)}):")
        for table in tables:
            cursor.execute(f"SELECT COUNT(*) FROM {table[0]}")
            count = cursor.fetchone()[0]
            print(f"  - {table[0]}: {count} rows")

        # Verify indexes
        cursor.execute("SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%' ORDER BY name;")
        indexes = cursor.fetchall()
        print(f"\nIndexes created ({len(indexes)}):")
        for idx in indexes:
            print(f"  - {idx[0]}")

    except sqlite3.Error as e:
        print(f"Error applying schema: {e}")
        conn.rollback()
        sys.exit(1)
    finally:
        conn.close()

    print("\nDatabase initialization complete!")
    print(f"Database location: {db_path}")


def reset_database(db_path: Path | None = None) -> None:
    """
    Completely reset the database by deleting and recreating it.
    USE WITH CAUTION - this deletes all data!
    """
    db_path = db_path or get_db_path()

    if db_path.exists():
        print(f"WARNING: This will DELETE all data in {db_path}")
        response = input("Type 'DELETE' to confirm: ")
        if response != 'DELETE':
            print("Aborted.")
            return

        os.remove(db_path)
        print(f"Deleted: {db_path}")

    init_database(db_path)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Initialize The 559 Newsletter database"
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset database (DELETE ALL DATA)"
    )
    parser.add_argument(
        "--db-path",
        type=str,
        help="Custom database path"
    )

    args = parser.parse_args()

    db_path = Path(args.db_path) if args.db_path else None

    if args.reset:
        reset_database(db_path)
    else:
        init_database(db_path)
