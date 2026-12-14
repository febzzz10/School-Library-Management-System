"""SQLite database backup and restore.

Backups are timestamped copies of ``library.db``. Restore always creates an
automatic safety backup of the current database first, then replaces it.
"""

import os
import shutil
import sqlite3
from datetime import datetime

from app import config, database, utils
from services import ServiceError

_backup_folder = None


def set_backup_folder(path: str):
    """Update the backup folder at runtime (overrides config.BACKUPS_DIR)."""
    global _backup_folder
    _backup_folder = path


def _timestamp_for_filename() -> str:
    """Filesystem-safe timestamp: YYYY-MM-DD_HH-MM-SS."""
    return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def _resolve_dir(path, default) -> str:
    """Resolve a folder setting; relative paths live under the app data dir."""
    target = path or default
    if not os.path.isabs(target):
        target = os.path.join(config.DATA_DIR, target)
    return target


def backup_database(directory: str = None) -> str:
    """Copy the live database to a timestamped file in the backups folder.

    Uses SQLite's online backup API so the copy is consistent even if the app
    is mid-write. Returns the saved path.
    """
    if not os.path.exists(config.DATABASE_PATH):
        raise ServiceError("No database file found to back up.")

    target_dir = _resolve_dir(directory or _backup_folder, config.BACKUPS_DIR)
    os.makedirs(target_dir, exist_ok=True)
    filename = f"library_backup_{_timestamp_for_filename()}.db"
    dest = os.path.join(target_dir, filename)

    source = backup_conn = None
    try:
        source = sqlite3.connect(config.DATABASE_PATH)
        backup_conn = sqlite3.connect(dest)
        with backup_conn:
            source.backup(backup_conn)
    except sqlite3.Error as exc:
        raise ServiceError(
            "Backup failed. Please check folder permission."
        ) from exc
    finally:
        if backup_conn is not None:
            backup_conn.close()
        if source is not None:
            source.close()

    utils.set_setting("last_backup_at", utils.now_timestamp())
    utils.log_activity("DB_BACKUP", f"Database backup created: {dest}")
    return dest


_REQUIRED_TABLES = {"books", "students", "book_issues", "settings", "activity_logs"}


def restore_database(backup_path: str) -> str:
    """Replace the current database with a selected backup file.

    A safety backup of the current database is created first. Returns the path
    of that safety backup so the UI can mention it.
    """
    if not backup_path or not os.path.exists(backup_path):
        raise ServiceError("Selected backup file could not be found.")

    if not _looks_like_sqlite(backup_path):
        raise ServiceError("The selected file is not a valid database backup.")

    # 1) Validate backup integrity before touching the live file.
    try:
        check = sqlite3.connect(backup_path)
        integrity = check.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            check.close()
            raise ServiceError("The backup file is corrupted and cannot be restored.")
        tables = {
            r[0] for r in check.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        check.close()
        missing = _REQUIRED_TABLES - tables
        if missing:
            raise ServiceError(
                f"The backup is missing required tables: {', '.join(sorted(missing))}."
            )
    except sqlite3.Error as exc:
        raise ServiceError("Could not validate the backup file.") from exc

    # 2) Auto-backup current database before overwriting.
    safety_path = None
    if os.path.exists(config.DATABASE_PATH):
        safety_dir = os.path.join(config.BACKUPS_DIR, "auto_before_restore")
        try:
            safety_path = backup_database(safety_dir)
        except ServiceError:
            # If even the safety backup fails, fall back to a plain file copy.
            os.makedirs(safety_dir, exist_ok=True)
            safety_path = os.path.join(
                safety_dir, f"pre_restore_{_timestamp_for_filename()}.db"
            )
            shutil.copy2(config.DATABASE_PATH, safety_path)

    # 3) Replace the live database file only after a complete copy, and drop
    #    stale WAL sidecars so they are not replayed onto the restored file.
    temp_path = config.DATABASE_PATH + ".restore-tmp"
    try:
        shutil.copy2(backup_path, temp_path)
        for suffix in ("-wal", "-shm"):
            sidecar = config.DATABASE_PATH + suffix
            if os.path.exists(sidecar):
                os.remove(sidecar)
        os.replace(temp_path, config.DATABASE_PATH)
    except OSError as exc:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        raise ServiceError(
            "Restore failed while replacing the database file."
        ) from exc

    # 4) Make sure the restored database has the required schema/objects.
    try:
        database.initialize_database()
    except database.DatabaseError as exc:
        # Try to roll back from the safety backup.
        if safety_path and os.path.exists(safety_path):
            try:
                shutil.copy2(safety_path, config.DATABASE_PATH)
                database.initialize_database()
            except (OSError, database.DatabaseError):
                pass
        raise ServiceError(
            "The backup was restored but the schema could not be verified. "
            "Try restoring again or contact support."
        ) from exc

    utils.log_activity("DB_RESTORE", f"Database restored from: {backup_path}")
    return safety_path


def last_backup_display() -> str:
    """Human-friendly last backup time, or a placeholder."""
    value = utils.get_setting("last_backup_at", "")
    if not value:
        return "No backup created yet."
    parsed = utils.parse_date(value)
    if parsed is None:
        return value
    # value is a full timestamp; show date + time.
    try:
        dt = datetime.strptime(value, utils.DATETIME_FORMAT)
        return dt.strftime("%d %B %Y, %I:%M %p")
    except ValueError:
        return value


def _looks_like_sqlite(path: str) -> bool:
    """Verify a file starts with the SQLite magic header."""
    try:
        with open(path, "rb") as handle:
            return handle.read(16).startswith(b"SQLite format 3")
    except OSError:
        return False
