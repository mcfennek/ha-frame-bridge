"""Local image library: metadata in SQLite, files under /data, named only by generated ids."""
from __future__ import annotations

import re
import sqlite3
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

ID_RE = re.compile(r"^[0-9a-f]{32}$")


class InvalidImageId(ValueError):
    pass


@dataclass
class ImageRecord:
    id: str
    title: str
    created_at: str
    width: int
    height: int
    source_width: int
    source_height: int
    fit_mode: str
    original_name: str
    size_bytes: int
    tv_content_id: str | None = None
    matte: str = "none"
    tv_variant: str = "full"  # which copy is on the TV: full (4K, no matte) or matte (1920x1080)

    def to_dict(self) -> dict:
        return asdict(self)


def validate_id(image_id: str) -> str:
    """Ids are 32 hex chars, so they can never contain a path separator or '..'."""
    if not isinstance(image_id, str) or not ID_RE.match(image_id):
        raise InvalidImageId(image_id)
    return image_id


class ImageStore:
    def __init__(self, db_path: Path, images_dir: Path, thumbs_dir: Path):
        self.images_dir = images_dir
        self.thumbs_dir = thumbs_dir
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                source_width INTEGER NOT NULL,
                source_height INTEGER NOT NULL,
                fit_mode TEXT NOT NULL,
                original_name TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                tv_content_id TEXT,
                matte TEXT NOT NULL DEFAULT 'none',
                tv_variant TEXT NOT NULL DEFAULT 'full'
            )"""
        )
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(images)")}
        if "matte" not in cols:  # databases from 0.1.x
            self._db.execute("ALTER TABLE images ADD COLUMN matte TEXT NOT NULL DEFAULT 'none'")
        if "tv_variant" not in cols:  # databases up to 0.2.2
            self._db.execute("ALTER TABLE images ADD COLUMN tv_variant TEXT NOT NULL DEFAULT 'full'")
        # every copy this add-on put on the TV, so an existing one can be reused instead of uploading again
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS tv_copies (
                content_id TEXT PRIMARY KEY,
                image_id TEXT NOT NULL,
                variant TEXT NOT NULL,
                matte TEXT NOT NULL
            )"""
        )
        self._db.execute(
            "INSERT OR IGNORE INTO tv_copies SELECT tv_content_id, id, tv_variant, "
            "CASE WHEN tv_variant='full' THEN 'none' ELSE matte END FROM images WHERE tv_content_id IS NOT NULL"
        )
        self._db.commit()

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def image_path(self, image_id: str) -> Path:
        return self.images_dir / f"{validate_id(image_id)}.jpg"

    def thumb_path(self, image_id: str) -> Path:
        return self.thumbs_dir / f"{validate_id(image_id)}.jpg"

    def add(self, record: ImageRecord) -> ImageRecord:
        validate_id(record.id)
        if not record.created_at:
            record.created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            self._db.execute(
                "INSERT INTO images VALUES (:id,:title,:created_at,:width,:height,:source_width,"
                ":source_height,:fit_mode,:original_name,:size_bytes,:tv_content_id,:matte,:tv_variant)",
                record.to_dict(),
            )
            self._db.commit()
        return record

    def upsert(self, record: ImageRecord) -> ImageRecord:
        """Adds a picture or replaces the file data of one with a fixed id (the to-do picture).
        Matte and copies on the TV are kept; the caller decides what happens to them."""
        validate_id(record.id)
        with self._lock:
            self._db.execute(
                "INSERT INTO images VALUES (:id,:title,:created_at,:width,:height,:source_width,"
                ":source_height,:fit_mode,:original_name,:size_bytes,:tv_content_id,:matte,:tv_variant) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title, created_at=excluded.created_at, "
                "width=excluded.width, height=excluded.height, source_width=excluded.source_width, "
                "source_height=excluded.source_height, fit_mode=excluded.fit_mode, "
                "original_name=excluded.original_name, size_bytes=excluded.size_bytes",
                record.to_dict(),
            )
            self._db.commit()
        return record

    def get(self, image_id: str) -> ImageRecord | None:
        validate_id(image_id)
        with self._lock:
            row = self._db.execute("SELECT * FROM images WHERE id=?", (image_id,)).fetchone()
        return ImageRecord(**dict(row)) if row else None

    def list(self) -> list[ImageRecord]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM images ORDER BY created_at DESC").fetchall()
        return [ImageRecord(**dict(r)) for r in rows]

    def count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM images").fetchone()[0]

    def set_tv_content_id(self, image_id: str, content_id: str | None, variant: str = "full",
                          matte: str | None = None) -> None:
        """Marks the copy currently in use for this picture (and records it as one of its copies)."""
        validate_id(image_id)
        with self._lock:
            self._db.execute("UPDATE images SET tv_content_id=?, tv_variant=? WHERE id=?",
                             (content_id, variant, image_id))
            if content_id:
                self._db.execute(
                    "INSERT INTO tv_copies VALUES (?,?,?,?) ON CONFLICT(content_id) DO UPDATE SET "
                    "image_id=excluded.image_id, variant=excluded.variant, matte=excluded.matte",
                    (content_id, image_id, variant, matte or "none"))
            self._db.commit()

    def copies(self, image_id: str) -> list[dict]:
        validate_id(image_id)
        with self._lock:
            rows = self._db.execute("SELECT * FROM tv_copies WHERE image_id=?", (image_id,)).fetchall()
        return [dict(r) for r in rows]

    def set_copy_matte(self, content_id: str, matte: str) -> None:
        with self._lock:
            self._db.execute("UPDATE tv_copies SET matte=? WHERE content_id=?", (matte, content_id))
            self._db.commit()

    def forget_copy(self, content_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM tv_copies WHERE content_id=?", (content_id,))
            self._db.execute("UPDATE images SET tv_content_id=NULL, tv_variant='full' WHERE tv_content_id=?",
                             (content_id,))
            self._db.commit()

    def set_matte(self, image_id: str, matte: str) -> None:
        validate_id(image_id)
        with self._lock:
            self._db.execute("UPDATE images SET matte=? WHERE id=?", (matte, image_id))
            self._db.commit()

    def find_by_tv_content_id(self, content_id: str) -> ImageRecord | None:
        """The gallery picture a TV copy belongs to (current or an older copy)."""
        with self._lock:
            row = self._db.execute("SELECT * FROM images WHERE tv_content_id=?", (content_id,)).fetchone()
            if row is None:
                row = self._db.execute(
                    "SELECT images.* FROM images JOIN tv_copies ON tv_copies.image_id = images.id "
                    "WHERE tv_copies.content_id=?", (content_id,)).fetchone()
        return ImageRecord(**dict(row)) if row else None

    def delete(self, image_id: str) -> bool:
        """Deletes the local copy only. Images on the TV are never touched here."""
        validate_id(image_id)
        with self._lock:
            cur = self._db.execute("DELETE FROM images WHERE id=?", (image_id,))
            self._db.execute("DELETE FROM tv_copies WHERE image_id=?", (image_id,))
            self._db.commit()
        for p in (self.image_path(image_id), self.thumb_path(image_id)):
            p.unlink(missing_ok=True)
        return cur.rowcount > 0

    def disk_usage(self) -> int:
        return sum(p.stat().st_size for d in (self.images_dir, self.thumbs_dir) for p in d.glob("*.jpg"))
