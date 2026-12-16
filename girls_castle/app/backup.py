"""Full data backup and restore, independent of the database host.

The backup is one gzip file of JSON lines: a header line, then one line per row of every table
(pictures and recordings stored in the database included). It lets the data move to a new database,
for example before Render's free PostgreSQL expires.

    flask export-data backup.jsonl.gz          # or Admin -> Dashboard -> Download full backup
    flask db upgrade && flask import-data backup.jsonl.gz [--wipe]

The file holds personal data and password hashes: keep it private."""
import base64
import gzip
import json
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import Integer, func, insert, select, text

from .extensions import db
from .models.base import utcnow

FORMAT = "girls-castle-backup"
VERSION = 1
BATCH = 200


def _encode(value):
    if isinstance(value, datetime):
        return {"$dt": value.isoformat()}
    if isinstance(value, date):
        return {"$d": value.isoformat()}
    if isinstance(value, time):
        return {"$t": value.isoformat()}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"$b": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, Decimal):
        return {"$n": str(value)}
    return value


def _decode(value):
    if isinstance(value, dict) and len(value) == 1:
        (tag, raw), = value.items()
        if tag == "$dt":
            return datetime.fromisoformat(raw)
        if tag == "$d":
            return date.fromisoformat(raw)
        if tag == "$t":
            return time.fromisoformat(raw)
        if tag == "$b":
            return base64.b64decode(raw)
        if tag == "$n":
            return Decimal(raw)
    return value


def _tables():
    return [t for t in db.metadata.sorted_tables]


def _alembic_revision():
    try:
        return db.session.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:
        db.session.rollback()
        return None


def export_data(fileobj):
    """Write the backup to a binary file object. Returns {table: row count}."""
    counts = {}
    with gzip.GzipFile(fileobj=fileobj, mode="wb", compresslevel=5) as gz:
        def line(obj):
            gz.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")

        tables = _tables()
        line({"format": FORMAT, "version": VERSION, "created": utcnow().isoformat(),
              "alembic": _alembic_revision(), "tables": [t.name for t in tables]})
        conn = db.session.connection()
        for table in tables:
            n = 0
            order = list(table.primary_key.columns) or list(table.columns)[:1]
            result = conn.execution_options(stream_results=True, yield_per=BATCH).execute(
                select(table).order_by(*order))
            for row in result.mappings():
                line({"t": table.name, "r": {k: _encode(v) for k, v in row.items()}})
                n += 1
            counts[table.name] = n
        line({"end": True, "counts": counts})
    return counts


def _read(path_or_file):
    gz = gzip.open(path_or_file, "rb")
    header = json.loads(gz.readline())
    if header.get("format") != FORMAT:
        gz.close()
        raise ValueError("This is not a Girls' Castle backup file.")
    if header.get("version", 0) > VERSION:
        gz.close()
        raise ValueError("This backup was made by a newer version of the platform.")
    return gz, header


def existing_rows():
    """Tables in the current database that already hold rows."""
    return {t.name: n for t in _tables()
            if (n := db.session.execute(select(func.count()).select_from(t)).scalar())}


def import_data(path_or_file, wipe=False):
    """Load a backup into the current database (schema must already exist: run `flask db upgrade` first).
    Refuses to mix with existing rows unless wipe=True, which deletes every row first. Returns {table: rows}."""
    gz, header = _read(path_or_file)
    try:
        current = _alembic_revision()
        if header.get("alembic") and current and header["alembic"] != current:
            raise ValueError(f"The backup is from database version {header['alembic']}, but this database is at "
                             f"{current}. Run `flask db upgrade` on the same code version as the backup.")
        by_name = {t.name: t for t in _tables()}
        unknown = [n for n in header.get("tables", []) if n not in by_name]
        if unknown:
            raise ValueError("The backup has tables this version does not know: " + ", ".join(unknown))
        busy = existing_rows()
        if busy and not wipe:
            raise ValueError("The database is not empty (" + ", ".join(f"{k}: {v}" for k, v in busy.items())
                             + "). Use --wipe to replace everything in it.")
        if wipe:
            for table in reversed(_tables()):
                db.session.execute(table.delete())

        # Rows arrive table by table in dependency order (parents first), so foreign keys are satisfied.
        counts, pending, pending_table, finished = {}, [], None, False

        def flush():
            if pending:
                db.session.execute(insert(by_name[pending_table]), pending)
                counts[pending_table] = counts.get(pending_table, 0) + len(pending)
                pending.clear()

        for raw in gz:
            item = json.loads(raw)
            if item.get("end"):
                finished = True
                break
            if item["t"] != pending_table:
                flush()
                pending_table = item["t"]
            pending.append({k: _decode(v) for k, v in item["r"].items()})
            if len(pending) >= BATCH:
                flush()
        flush()
        if not finished:
            raise ValueError("The backup file is incomplete (it was cut off while downloading or copying).")
        _reset_sequences()
        db.session.commit()
        return counts
    except Exception:
        db.session.rollback()
        raise
    finally:
        gz.close()


def _reset_sequences():
    """PostgreSQL keeps its own id counters: move them past the restored ids so new rows don't collide."""
    if db.engine.dialect.name != "postgresql":
        return
    for table in _tables():
        pk = list(table.primary_key.columns)
        if len(pk) != 1 or not isinstance(pk[0].type, Integer):
            continue
        seq = db.session.execute(text("SELECT pg_get_serial_sequence(:t, :c)"),
                                 {"t": table.name, "c": pk[0].name}).scalar()
        if seq:
            db.session.execute(text(f'SELECT setval(:s, COALESCE((SELECT MAX("{pk[0].name}") FROM "{table.name}"), 0) + 1, false)'),
                               {"s": seq})
