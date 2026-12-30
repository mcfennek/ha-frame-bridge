"""Show a gallery picture at a set time (e.g. midnight on New Year's Eve).

- The picture is put on the TV when the schedule is created, so at the set time it only has to be
  selected (about a second) instead of uploaded.
- A minute before, the art connection is opened, so the switch itself is not delayed by connecting.
- If the TV does not answer at the set time, it is tried again every 20 seconds for 15 minutes.
- Schedules are kept in the database and survive restarts; one missed by more than 15 minutes
  (add-on was not running) is marked as missed instead of running late.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .frame import FrameError

_LOGGER = logging.getLogger(__name__)

GRACE = timedelta(minutes=15)
RETRY_EVERY = 20.0
WARMUP = timedelta(seconds=60)
MAX_SLEEP = 30.0


class ScheduleError(ValueError):
    """Shown to the user as is."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ScheduleStore:
    def __init__(self, db_path: Path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS schedules (
                id TEXT PRIMARY KEY, image_id TEXT NOT NULL, run_at TEXT NOT NULL,
                status TEXT NOT NULL, created TEXT NOT NULL, done_at TEXT, error TEXT,
                prepared_cid TEXT)"""
        )
        self._db.commit()

    def add(self, image_id: str, run_at: datetime) -> dict:
        sid = uuid.uuid4().hex[:12]
        with self._lock:
            self._db.execute("INSERT INTO schedules VALUES (?,?,?,?,?,?,?,?)",
                             (sid, image_id, run_at.astimezone(timezone.utc).isoformat(), "pending",
                              _now().isoformat(timespec="seconds"), None, None, None))
            self._db.commit()
        return self.get(sid)

    def get(self, sid: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM schedules WHERE id=?", (sid,)).fetchone()
        return dict(row) if row else None

    def list(self, include_finished: bool = True) -> list[dict]:
        q = "SELECT * FROM schedules" + ("" if include_finished else " WHERE status='pending'")
        with self._lock:
            rows = self._db.execute(q + " ORDER BY run_at").fetchall()
        return [dict(r) for r in rows]

    def update(self, sid: str, **fields: Any) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._db.execute(f"UPDATE schedules SET {cols} WHERE id=?", (*fields.values(), sid))
            self._db.commit()

    def next_pending(self) -> dict | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM schedules WHERE status='pending' ORDER BY run_at LIMIT 1").fetchone()
        return dict(row) if row else None

    def forget_image(self, image_id: str) -> None:
        with self._lock:
            self._db.execute("UPDATE schedules SET status='cancelled', error='Bild gelöscht' "
                             "WHERE image_id=? AND status='pending'", (image_id,))
            self._db.commit()

    def prune(self, keep: int = 20) -> None:
        """Keep only the newest finished entries."""
        with self._lock:
            self._db.execute(
                "DELETE FROM schedules WHERE status!='pending' AND id NOT IN (SELECT id FROM schedules "
                "WHERE status!='pending' ORDER BY run_at DESC LIMIT ?)", (keep,))
            self._db.commit()


class Scheduler:
    def __init__(self, bridge, store: ScheduleStore):
        self.bridge = bridge
        self.store = store
        self.tz: ZoneInfo = _zone(os.environ.get("TZ")) or ZoneInfo("Europe/Berlin")
        self._wake = asyncio.Event()
        self._warmed: set[str] = set()

    async def load_timezone(self) -> None:
        """Home Assistant's own time zone, so 00:00 means midnight in the house."""
        try:
            tz = _zone((await self.bridge.ha.config() or {}).get("time_zone"))
        except Exception:  # noqa: BLE001
            tz = None
        if tz:
            self.tz = tz
        _LOGGER.info("Zeitplan in Zeitzone %s", self.tz.key)

    # ---------- API side ----------
    def parse_time(self, value: str) -> datetime:
        try:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError:
            raise ScheduleError("Zeit bitte als JJJJ-MM-TTTHH:MM angeben, z. B. 2027-01-01T00:00.") from None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=self.tz)
        return dt

    async def add(self, image_id: str, when: str) -> dict:
        if self.bridge.store.get(image_id) is None:
            raise KeyError(image_id)
        run_at = self.parse_time(when)
        if run_at <= _now():
            raise ScheduleError("Der Zeitpunkt liegt in der Vergangenheit.")
        if run_at > _now() + timedelta(days=366):
            raise ScheduleError("Höchstens ein Jahr im Voraus.")
        entry = self.store.add(image_id, run_at)
        try:
            cid = await self.bridge.prepare_copy(image_id)
            self.store.update(entry["id"], prepared_cid=cid)
        except FrameError as exc:
            # still scheduled: the picture goes up at the set time instead (takes a few seconds)
            self.store.update(entry["id"], error=f"Noch nicht auf dem Fernseher: {exc}")
        self._wake.set()
        _LOGGER.info("Geplant: Bild %s am %s", image_id, run_at.astimezone(self.tz).isoformat())
        return self.describe(self.store.get(entry["id"]))

    def cancel(self, sid: str) -> bool:
        entry = self.store.get(sid)
        if not entry or entry["status"] != "pending":
            return False
        self.store.update(sid, status="cancelled", done_at=_now().isoformat(timespec="seconds"))
        self._wake.set()
        return True

    def describe(self, entry: dict) -> dict:
        rec = self.bridge.store.get(entry["image_id"]) if entry else None
        run_at = datetime.fromisoformat(entry["run_at"]).astimezone(self.tz)
        return {
            "id": entry["id"], "image_id": entry["image_id"], "title": rec.title if rec else None,
            "run_at": run_at.isoformat(), "run_at_text": run_at.strftime("%d.%m.%Y %H:%M"),
            "time_zone": self.tz.key, "status": entry["status"], "prepared": bool(entry["prepared_cid"]),
            "done_at": entry["done_at"], "error": entry["error"],
        }

    def list(self) -> list[dict]:
        return [self.describe(e) for e in self.store.list()]

    # ---------- runner ----------
    async def run_forever(self) -> None:
        await self.load_timezone()
        for e in self.store.list(include_finished=False):  # missed while the add-on was not running
            if datetime.fromisoformat(e["run_at"]) < _now() - GRACE:
                self.store.update(e["id"], status="missed", done_at=_now().isoformat(timespec="seconds"),
                                  error="Add-on lief zum geplanten Zeitpunkt nicht.")
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the loop must survive anything
                _LOGGER.exception("Zeitplan-Fehler")
                await asyncio.sleep(5)

    async def _tick(self) -> None:
        entry = self.store.next_pending()
        if entry is None:
            await self._sleep(MAX_SLEEP * 10)
            return
        run_at = datetime.fromisoformat(entry["run_at"])
        left = (run_at - _now()).total_seconds()
        if left > 0:
            warm = WARMUP.total_seconds()
            if left > warm:
                await self._sleep(min(left - warm, MAX_SLEEP))  # wake up at the warm-up mark
                return
            if entry["id"] not in self._warmed:
                self._warmed.add(entry["id"])
                asyncio.create_task(self._warm_up())
            await self._sleep(min(left, MAX_SLEEP))  # then exactly at the set time
            return
        await self._execute(entry, run_at)

    async def _warm_up(self) -> None:
        try:
            await self.bridge.frame.status()  # opens the art connection ahead of time
        except Exception:  # noqa: BLE001
            pass

    async def _execute(self, entry: dict, run_at: datetime) -> None:
        sid = entry["id"]
        try:
            await self.bridge.display(entry["image_id"])
        except KeyError:
            self.store.update(sid, status="failed", done_at=_now().isoformat(timespec="seconds"),
                              error="Bild nicht mehr in der Galerie.")
            return
        except FrameError as exc:
            if _now() - run_at < GRACE:
                _LOGGER.warning("Geplante Anzeige %s: %s – neuer Versuch in %ss", sid, exc, int(RETRY_EVERY))
                self.store.update(sid, error=f"Versuch fehlgeschlagen: {exc}")
                await self._sleep(RETRY_EVERY)
                return
            self.store.update(sid, status="failed", done_at=_now().isoformat(timespec="seconds"),
                              error=f"Fernseher nicht erreichbar: {exc}")
            _LOGGER.error("Geplante Anzeige %s aufgegeben: %s", sid, exc)
            return
        late = (_now() - run_at).total_seconds()
        self.store.update(sid, status="done", done_at=_now().isoformat(timespec="seconds"), error=None)
        self.store.prune()
        _LOGGER.info("Geplante Anzeige %s ausgeführt (%.1f s nach dem Zeitpunkt)", sid, late)

    async def _sleep(self, seconds: float) -> None:
        self._wake.clear()
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=max(seconds, 0.05))
        except asyncio.TimeoutError:
            pass


def _zone(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
