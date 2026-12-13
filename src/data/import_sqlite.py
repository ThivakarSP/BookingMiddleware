"""Copy an integrity-checked SQLite backup into an empty, migrated PostgreSQL database."""
import argparse
from datetime import datetime
from pathlib import Path
import sqlite3

from sqlalchemy import inspect, create_engine, func, select, text

from src.data.database import engine
from src.data.models import Base, Booking, LegacyFraudBookingReference, ensure_tzaware


def transfer(backup: Path):
    if not backup.is_file() or engine.dialect.name != "postgresql":
        raise ValueError("Require an existing SQLite backup and a PostgreSQL destination")
    source = create_engine("sqlite://", creator=lambda: sqlite3.connect(
        backup.resolve().as_uri() + "?mode=ro", uri=True))
    try:
        with source.connect() as src, engine.begin() as dest:
            if src.scalar(text("PRAGMA integrity_check")) != "ok":
                raise ValueError("SQLite integrity check failed")
            if dest.scalar(text("SELECT version_num FROM alembic_version")) != "ca94e7f028ab":
                raise ValueError("Unexpected PostgreSQL revision")
            tables = Base.metadata.sorted_tables
            for table in tables:
                dest.execute(text(f'LOCK TABLE "{table.name}" IN SHARE ROW EXCLUSIVE MODE'))
                if dest.scalar(select(func.count()).select_from(table)):
                    raise ValueError(f"Destination {table.name} already contains records")
            archive = LegacyFraudBookingReference.__table__
            references = {}
            for table in tables:
                if table is archive:
                    continue
                def normalized(row):
                    return {key: ensure_tzaware(value) if isinstance(value, datetime) else value
                            for key, value in row.items()}
                source_columns = {col["name"] for col in inspect(src).get_columns(table.name)}
                fields = [col for col in table.c if col.name in source_columns]
                rows = [dict.fromkeys(table.c.keys()) | normalized(row)
                        for row in src.execute(select(*fields).order_by(table.c.id)).mappings()]
                if table.name == "fraud_scores":
                    booking_ids = set(dest.scalars(select(Booking.id)))
                    for row in rows:
                        original = row["booking_id"]
                        if original is not None and original not in booking_ids:
                            references[row["id"]] = original
                            row["booking_id"] = None
                if rows:
                    dest.execute(table.insert(), rows)
                copied = [normalized(row) for row in dest.execute(select(table).order_by(table.c.id)).mappings()]
                if rows != copied:
                    raise ValueError(f"Record comparison failed for {table.name}")
                print(f"{table.name}: {len(rows)} records verified")
            if references:
                dest.execute(archive.insert(), [{"fraud_score_id": k, "original_booking_id": v}
                                                for k, v in references.items()])
            if dict(dest.execute(select(archive)).tuples().all()) != references:
                raise ValueError("Reconciliation table differs from source references")
            print(f"{len(references)} original booking references verified")
    finally:
        source.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    transfer(parser.parse_args().backup)

