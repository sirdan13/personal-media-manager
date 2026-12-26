from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from app.core.config import settings

_is_sqlite = settings.DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False} if _is_sqlite else {}
engine_kwargs = {"connect_args": connect_args}
if _is_sqlite:
    # Avoid SELECT 1 overhead on every checkout and enlarge pool for parallel thumbnail requests
    engine_kwargs["pool_pre_ping"] = False
    if ":memory:" not in settings.DATABASE_URL:
        engine_kwargs["pool_size"] = 20
        engine_kwargs["max_overflow"] = 20
else:
    engine_kwargs["pool_pre_ping"] = True

engine = create_engine(settings.DATABASE_URL, **engine_kwargs)

# Enable SQLite performance PRAGMAs (64MB cache, 256MB mmap, in-memory temp B-trees, 64MB WAL limit)
if _is_sqlite:
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA cache_size=-65536")
        cursor.execute("PRAGMA temp_store=MEMORY")
        cursor.execute("PRAGMA mmap_size=268435456")
        cursor.execute("PRAGMA journal_size_limit=67108864")
        cursor.close()

    # Set WAL mode once on engine creation instead of every checkout
    if ":memory:" not in settings.DATABASE_URL:
        try:
            with engine.connect() as _wal_conn:
                _wal_conn.exec_driver_sql("PRAGMA journal_mode=WAL")
                _wal_conn.commit()
        except Exception as e:
            print("WAL setup warning:", e)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def run_db_migrations(target_engine):
    """Safely add new columns and missing performance indexes to existing SQLite tables."""
    from sqlalchemy import text
    with target_engine.connect() as conn:
        # Check users table
        try:
            res = conn.execute(text("PRAGMA table_info(users)"))
            cols = [row[1] for row in res.fetchall()]
            if cols and "thumbnail_profile" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN thumbnail_profile VARCHAR(20) NOT NULL DEFAULT 'balanced'"))
                conn.commit()
        except Exception as e:
            print("Migration warning (users):", e)

        # Check media table
        try:
            res = conn.execute(text("PRAGMA table_info(media)"))
            cols = [row[1] for row in res.fetchall()]
            if cols:
                if "is_live_photo" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN is_live_photo INTEGER NOT NULL DEFAULT 0"))
                if "live_video_media_id" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN live_video_media_id VARCHAR(36)"))
                if "dhash" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN dhash VARCHAR(16)"))
                if "latitude" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN latitude FLOAT"))
                if "longitude" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN longitude FLOAT"))
                if "place_name" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN place_name VARCHAR(255)"))
                if "is_favorite" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0"))
                if "copies_count" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN copies_count INTEGER NOT NULL DEFAULT 0"))
                if "distinct_sources_count" not in cols:
                    conn.execute(text("ALTER TABLE media ADD COLUMN distinct_sources_count INTEGER NOT NULL DEFAULT 0"))
                conn.commit()
        except Exception as e:
            print("Migration warning (media):", e)

        # Check sources table
        try:
            res = conn.execute(text("PRAGMA table_info(sources)"))
            cols = [row[1] for row in res.fetchall()]
            if cols:
                if "role" not in cols:
                    conn.execute(text("ALTER TABLE sources ADD COLUMN role VARCHAR(30) NOT NULL DEFAULT 'primary'"))
                if "excluded_paths" not in cols:
                    conn.execute(text("ALTER TABLE sources ADD COLUMN excluded_paths TEXT"))
                if "notes" not in cols:
                    conn.execute(text("ALTER TABLE sources ADD COLUMN notes TEXT"))
                conn.commit()
        except Exception as e:
            print("Migration warning (sources):", e)

        # Check files table
        try:
            res = conn.execute(text("PRAGMA table_info(files)"))
            cols = [row[1] for row in res.fetchall()]
            if cols:
                if "trash_relative_path" not in cols:
                    conn.execute(text("ALTER TABLE files ADD COLUMN trash_relative_path TEXT"))
                if "trashed_at" not in cols:
                    conn.execute(text("ALTER TABLE files ADD COLUMN trashed_at DATETIME"))
                conn.commit()
        except Exception as e:
            print("Migration warning (files):", e)

        # Check backup_plans table
        try:
            res = conn.execute(text("PRAGMA table_info(backup_plans)"))
            cols = [row[1] for row in res.fetchall()]
            if cols:
                if "path_strategy" not in cols:
                    conn.execute(text("ALTER TABLE backup_plans ADD COLUMN path_strategy VARCHAR(30) NOT NULL DEFAULT 'mirror_source'"))
                if "path_pattern" not in cols:
                    conn.execute(text("ALTER TABLE backup_plans ADD COLUMN path_pattern VARCHAR(500) NOT NULL DEFAULT ''"))
                conn.commit()
        except Exception as e:
            print("Migration warning (backup_plans):", e)

        # Check ai_settings table & encrypt legacy plaintext api_keys at rest
        try:
            res = conn.execute(text("PRAGMA table_info(ai_settings)"))
            cols = [row[1] for row in res.fetchall()]
            if cols and "allow_cloud_metadata" not in cols:
                conn.execute(text("ALTER TABLE ai_settings ADD COLUMN allow_cloud_metadata INTEGER NOT NULL DEFAULT 1"))
                conn.commit()
            if cols and "api_key" in cols and ":memory:" not in settings.DATABASE_URL:
                from app.core.crypto import encrypt_secret, is_encrypted_secret
                plain_rows = conn.execute(
                    text("SELECT id, api_key FROM ai_settings WHERE api_key IS NOT NULL AND api_key != ''")
                ).fetchall()
                for row_id, raw_key in plain_rows:
                    if not is_encrypted_secret(raw_key):
                        conn.execute(
                            text("UPDATE ai_settings SET api_key = :enc WHERE id = :id"),
                            {"enc": encrypt_secret(raw_key), "id": row_id},
                        )
                conn.commit()
        except Exception as e:
            print("Migration warning (ai_settings):", e)

        # Create drifted and hot composite indexes idempotently
        index_statements = [
            "CREATE INDEX IF NOT EXISTS ix_media_dhash ON media (dhash)",
            "CREATE INDEX IF NOT EXISTS ix_media_place_name ON media (place_name)",
            "CREATE INDEX IF NOT EXISTS ix_media_is_favorite ON media (is_favorite)",
            "CREATE INDEX IF NOT EXISTS ix_media_user_type ON media (user_id, media_type)",
            "CREATE INDEX IF NOT EXISTS ix_media_coords ON media (latitude, longitude)",
            "CREATE INDEX IF NOT EXISTS ix_media_user_protection ON media (user_id, distinct_sources_count, copies_count)",
            "CREATE INDEX IF NOT EXISTS ix_files_availability_status ON files (availability_status)",
            "CREATE INDEX IF NOT EXISTS ix_files_source_status ON files (source_id, availability_status)",
            "CREATE INDEX IF NOT EXISTS ix_files_media_status ON files (media_id, availability_status)",
            "CREATE INDEX IF NOT EXISTS ix_files_trashed_at ON files (trashed_at)",
        ]
        for stmt in index_statements:
            try:
                conn.execute(text(stmt))
            except Exception as e:
                print(f"Migration warning ({stmt}):", e)
        conn.commit()

        # Setup SQLite FTS5 search index keyed by files.rowid (O(log N) insert/update/delete)
        ensure_files_fts(conn)
        # Keep media.copies_count and media.distinct_sources_count maintained via triggers
        ensure_media_count_triggers(conn)


def ensure_media_count_triggers(conn, commit: bool = True, force_backfill: bool = False) -> None:
    """Creates triggers keeping media.copies_count and media.distinct_sources_count in sync."""
    from sqlalchemy import text
    try:
        recompute_new = (
            "UPDATE media SET "
            "  copies_count = (SELECT COUNT(*) FROM files WHERE media_id = NEW.media_id AND availability_status NOT IN ('missing', 'trashed')), "
            "  distinct_sources_count = (SELECT COUNT(DISTINCT source_id) FROM files WHERE media_id = NEW.media_id AND availability_status NOT IN ('missing', 'trashed')) "
            "WHERE id = NEW.media_id;"
        )
        recompute_old = (
            "UPDATE media SET "
            "  copies_count = (SELECT COUNT(*) FROM files WHERE media_id = OLD.media_id AND availability_status NOT IN ('missing', 'trashed')), "
            "  distinct_sources_count = (SELECT COUNT(DISTINCT source_id) FROM files WHERE media_id = OLD.media_id AND availability_status NOT IN ('missing', 'trashed')) "
            "WHERE id = OLD.media_id;"
        )
        conn.execute(text(
            f"CREATE TRIGGER IF NOT EXISTS trg_files_counts_ai AFTER INSERT ON files BEGIN {recompute_new} END"
        ))
        conn.execute(text(
            f"CREATE TRIGGER IF NOT EXISTS trg_files_counts_ad AFTER DELETE ON files BEGIN {recompute_old} END"
        ))
        conn.execute(text(
            "CREATE TRIGGER IF NOT EXISTS trg_files_counts_au AFTER UPDATE OF availability_status, source_id, media_id ON files "
            f"BEGIN {recompute_old} {recompute_new} END"
        ))

        needs_backfill = force_backfill
        if not needs_backfill:
            has_active = conn.execute(
                text("SELECT 1 FROM files WHERE availability_status NOT IN ('missing', 'trashed') LIMIT 1")
            ).fetchone()
            has_nonzero = conn.execute(
                text("SELECT 1 FROM media WHERE copies_count > 0 LIMIT 1")
            ).fetchone()
            needs_backfill = bool(has_active and not has_nonzero)

        if needs_backfill:
            conn.execute(text("UPDATE media SET copies_count = 0, distinct_sources_count = 0"))
            conn.execute(text(
                "UPDATE media SET "
                "  copies_count = COALESCE((SELECT agg.c_files FROM (SELECT media_id, COUNT(*) AS c_files FROM files WHERE availability_status NOT IN ('missing', 'trashed') GROUP BY media_id) agg WHERE agg.media_id = media.id), 0), "
                "  distinct_sources_count = COALESCE((SELECT agg.c_sources FROM (SELECT media_id, COUNT(DISTINCT source_id) AS c_sources FROM files WHERE availability_status NOT IN ('missing', 'trashed') GROUP BY media_id) agg WHERE agg.media_id = media.id), 0)"
            ))
        if commit:
            conn.commit()
    except Exception as e:
        print("Migration warning (media_counts):", e)


_FTS_CONTENT_EXPR = (
    "COALESCE(f.filename, '') || ' ' || "
    "REPLACE(COALESCE(f.relative_path, ''), '/', ' ') || ' ' || "
    "COALESCE(f.extension, '') || ' ' || "
    "COALESCE(json_extract(f.metadata_json, '$.make'), json_extract(f.metadata_json, '$.Make'), '') || ' ' || "
    "COALESCE(json_extract(f.metadata_json, '$.model'), json_extract(f.metadata_json, '$.Model'), '') || ' ' || "
    "COALESCE(json_extract(f.metadata_json, '$.lens_model'), json_extract(f.metadata_json, '$.LensModel'), '') || ' ' || "
    "COALESCE(m.place_name, '') || ' ' || "
    "COALESCE(strftime('%Y-%m', COALESCE(m.captured_at, m.created_at)), '')"
)


def ensure_files_fts(conn, commit: bool = True) -> None:
    """Creates FTS5 virtual table + sync triggers and backfills once when empty."""
    from sqlalchemy import text
    try:
        conn.execute(text(
            "CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5("
            "  media_id UNINDEXED,"
            "  user_id UNINDEXED,"
            "  content,"
            "  tokenize='unicode61 remove_diacritics 2'"
            ")"
        ))
        conn.execute(text(
            "CREATE TRIGGER IF NOT EXISTS trg_files_fts_ai AFTER INSERT ON files BEGIN "
            "  INSERT INTO files_fts(rowid, media_id, user_id, content) "
            "  SELECT NEW.rowid, NEW.media_id, m.user_id, "
            "    COALESCE(NEW.filename, '') || ' ' || "
            "    REPLACE(COALESCE(NEW.relative_path, ''), '/', ' ') || ' ' || "
            "    COALESCE(NEW.extension, '') || ' ' || "
            "    COALESCE(json_extract(NEW.metadata_json, '$.make'), json_extract(NEW.metadata_json, '$.Make'), '') || ' ' || "
            "    COALESCE(json_extract(NEW.metadata_json, '$.model'), json_extract(NEW.metadata_json, '$.Model'), '') || ' ' || "
            "    COALESCE(json_extract(NEW.metadata_json, '$.lens_model'), json_extract(NEW.metadata_json, '$.LensModel'), '') || ' ' || "
            "    COALESCE(m.place_name, '') || ' ' || "
            "    COALESCE(strftime('%Y-%m', COALESCE(m.captured_at, m.created_at)), '') "
            "  FROM media m WHERE m.id = NEW.media_id; "
            "END"
        ))
        conn.execute(text(
            "CREATE TRIGGER IF NOT EXISTS trg_files_fts_ad AFTER DELETE ON files BEGIN "
            "  DELETE FROM files_fts WHERE rowid = OLD.rowid; "
            "END"
        ))
        conn.execute(text(
            "CREATE TRIGGER IF NOT EXISTS trg_files_fts_au AFTER UPDATE OF filename, relative_path, extension, metadata_json ON files BEGIN "
            "  DELETE FROM files_fts WHERE rowid = OLD.rowid; "
            "  INSERT INTO files_fts(rowid, media_id, user_id, content) "
            "  SELECT NEW.rowid, NEW.media_id, m.user_id, "
            "    COALESCE(NEW.filename, '') || ' ' || "
            "    REPLACE(COALESCE(NEW.relative_path, ''), '/', ' ') || ' ' || "
            "    COALESCE(NEW.extension, '') || ' ' || "
            "    COALESCE(json_extract(NEW.metadata_json, '$.make'), json_extract(NEW.metadata_json, '$.Make'), '') || ' ' || "
            "    COALESCE(json_extract(NEW.metadata_json, '$.model'), json_extract(NEW.metadata_json, '$.Model'), '') || ' ' || "
            "    COALESCE(json_extract(NEW.metadata_json, '$.lens_model'), json_extract(NEW.metadata_json, '$.LensModel'), '') || ' ' || "
            "    COALESCE(m.place_name, '') || ' ' || "
            "    COALESCE(strftime('%Y-%m', COALESCE(m.captured_at, m.created_at)), '') "
            "  FROM media m WHERE m.id = NEW.media_id; "
            "END"
        ))

        fts_count = conn.execute(text("SELECT count(*) FROM files_fts")).scalar() or 0
        files_count = conn.execute(text("SELECT count(*) FROM files")).scalar() or 0
        if fts_count == 0 and files_count > 0:
            conn.execute(text(
                f"INSERT INTO files_fts(rowid, media_id, user_id, content) "
                f"SELECT f.rowid, f.media_id, m.user_id, {_FTS_CONTENT_EXPR} "
                f"FROM files f JOIN media m ON m.id = f.media_id"
            ))
        if commit:
            conn.commit()
    except Exception as e:
        print("Migration warning (files_fts):", e)

def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
