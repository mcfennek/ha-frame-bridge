"""The to-do picture: one list (categories with items) shown as one picture on The Frame.

The picture always lives under one fixed gallery id ("Todo-Liste"). Each update replaces the local file,
puts the new version on the TV and deletes the previous TV copy, so the TV never fills up with old lists.

Two ways to draw it (option todo_render_mode, can be changed per list):
  hybrid  the AI paints only a background once per style; the add-on writes the list on top (instant, exact)
  ai      the AI draws the whole picture; updates are edits of the previous picture
A picture of a list handed in by the user (import) is read by the AI, shown as it is, and from then on
edited by the AI like in ai mode.

Updates that arrive while a picture is being made are collected and drawn in one go.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from PIL import Image

from . import imaging, todo_boxes, todo_render
from .ai import AIError, ImageAI
from .frame import FrameError
from .storage import ImageRecord

_LOGGER = logging.getLogger(__name__)

TODO_IMAGE_ID = "70d070d070d070d070d070d070d070d0"
GALLERY_TITLE = "Todo-Liste"
MODES = ("hybrid", "ai")
MAX_TEXT = 120
MAX_CATEGORIES = 12
MAX_ITEMS = 60
DEFAULT_STYLE = ("warm, textured handmade paper with delicate watercolor botanical accents along the edges, "
                 "calm and elegant, soft daylight")
WAIT_DEFAULT = 25.0


class TodoError(ValueError):
    """Wrong input; the message is shown to the user."""


def _clean(text: Any, what: str) -> str:
    t = " ".join(str(text or "").split())[:MAX_TEXT]
    if not t:
        raise TodoError(f"{what} darf nicht leer sein.")
    return t


def _key(text: str) -> str:
    return " ".join(text.split()).casefold()


def normalise_categories(categories: Any) -> list[dict]:
    if not isinstance(categories, list):
        raise TodoError("categories muss eine Liste sein.")
    out: list[dict] = []
    for c in categories:
        if not isinstance(c, dict):
            raise TodoError("Jede Kategorie braucht name und items.")
        name = _clean(c.get("name"), "Kategoriename")
        items = []
        for it in c.get("items") or []:
            if isinstance(it, str):
                it = {"text": it}
            if not isinstance(it, dict):
                raise TodoError("Ein Eintrag muss Text oder {text, done} sein.")
            items.append({"text": _clean(it.get("text"), "Eintrag"), "done": bool(it.get("done", False))})
        existing = next((x for x in out if _key(x["name"]) == _key(name)), None)
        if existing:
            existing["items"].extend(items)
        else:
            out.append({"name": name, "items": items})
    if len(out) > MAX_CATEGORIES:
        raise TodoError(f"Höchstens {MAX_CATEGORIES} Kategorien.")
    if sum(len(c["items"]) for c in out) > MAX_ITEMS:
        raise TodoError(f"Höchstens {MAX_ITEMS} Einträge insgesamt.")
    return out


def list_text(state: dict, with_done: bool = True) -> str:
    lines = []
    for c in state["categories"]:
        lines.append(f'Section "{c["name"]}":')
        for it in c["items"]:
            if with_done:
                lines.append(f'  [{"x" if it["done"] else " "}] {it["text"]}' + (" (done: crossed out)" if it["done"] else ""))
            else:
                lines.append(f'  [ ] {it["text"]}')
        if not c["items"]:
            lines.append("  (no entries)")
    return "\n".join(lines) or "(the list is empty)"


def background_prompt(style: str) -> str:
    return (
        "Create a background picture for a to-do list that will be shown on a 65-inch Samsung The Frame TV "
        f"in art mode. Style: {style or DEFAULT_STYLE}. Landscape 16:9. Absolutely no text, letters, numbers, "
        "symbols or paper sheets with writing. Keep the decorative details near the outer edges and leave the "
        "centre (about 80% of width and height) calm and low in detail, because a list will be placed on top."
    )


def full_prompt(state: dict) -> str:
    return (
        "Design a to-do list as a beautiful picture for a Samsung The Frame TV in art mode, landscape 16:9. "
        f"Style: {state.get('style') or DEFAULT_STYLE}. Title: \"{state['title']}\".\n"
        "Write EXACTLY the following entries, spelled exactly as given, and no other text:\n"
        f"{list_text(state)}\n"
        "Open entries get an empty checkbox, done entries a ticked checkbox and a line through the text. "
        "Show every section as its own clearly separated column or card. Lettering large and legible from "
        "three metres. Keep a margin of at least 8% on every side."
    )


def edit_prompt(state: dict, changes: list[str]) -> str:
    return (
        "This picture shows a to-do list. Apply these changes:\n"
        + "\n".join(f"- {c}" for c in changes)
        + "\nKeep everything else exactly as it is: layout, background, colours, lettering style and every other "
        "entry. New entries use the same lettering as the existing ones; done entries are crossed out and "
        "ticked in the style the picture already uses.\n"
        f"After the changes the list must read exactly (title \"{state['title']}\"):\n{list_text(state)}"
    )


def boxes_edit_prompt(state: dict, changes: list[str]) -> str:
    """For a user's picture whose ticks the add-on draws itself: the AI only changes entries."""
    return (
        "This picture shows a to-do list with empty checkboxes. Apply these changes:\n"
        + "\n".join(f"- {c}" for c in changes)
        + "\nKeep everything else exactly as it is: layout, background, colours, drawings, lettering style and every "
        "other entry. Every entry has its own empty square checkbox to its left, the same size and style as the "
        "existing ones. Keep ALL checkboxes empty: no ticks, no crosses, no lines through any text.\n"
        f"After the changes the list must read exactly:\n{list_text(state, with_done=False)}"
    )


def done_boxes(state: dict) -> set[int]:
    mapped = {it["box"] for c in state["categories"] for it in c["items"] if it.get("box") is not None}
    done = {it["box"] for c in state["categories"] for it in c["items"] if it.get("box") is not None and it["done"]}
    return done | {i for i in state.get("box_done") or [] if i not in mapped}


STRUCTURAL = {"add", "remove", "remove_category", "rename_category", "clear_done"}


class TodoBoard:
    def __init__(self, bridge, ai: ImageAI, wait: float = WAIT_DEFAULT):
        self.bridge = bridge
        self.ai = ai
        self.wait = wait
        self.dir = bridge.settings.todo_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state = self._load()
        self._loop = None
        self._pending: dict[str, Any] = {"changes": [], "display": False, "full": False, "background": False}
        self._worker: asyncio.Task | None = None
        self._done_rev = self.state["image"].get("revision", 0)
        self._migrate_boxes()
        self._warning: str | None = None

    def _migrate_boxes(self) -> None:
        """Lists from 0.8.0–0.8.2 kept boxes without their card and could be matched wrongly when the picture
        already had ticks. Detect and match once more; ticks follow the entries."""
        s = self.state
        boxes = s.get("boxes") or []
        if s.get("source") != "image" or not boxes or len(boxes[0]) > 4 or not self.canvas_file.exists():
            return
        try:
            new = todo_boxes.find_boxes(self.canvas_file.read_bytes())
        except Exception:  # noqa: BLE001 - keep the old state rather than fail at start
            _LOGGER.exception("Kästchen konnten nicht neu erkannt werden")
            return
        todo_boxes.assign(s["categories"], new)
        s["boxes"], s["box_done"] = new, []
        s["revision"] += 1  # the picture on the TV is redrawn on the next change or "show"
        self._save()
        _LOGGER.info("Todo: Kästchen neu zugeordnet (%d erkannt)", len(new))

    # ---------- persistence ----------
    @property
    def _state_file(self):
        return self.dir / "state.json"

    @property
    def background_file(self):
        return self.dir / "background.png"

    @property
    def current_file(self):
        """The picture as last drawn, in its own size (preview of a user's picture with ticks)."""
        return self.dir / "current.png"

    @property
    def canvas_file(self):
        """The last picture the AI drew or the user handed in, in its own size (basis for edits)."""
        return self.dir / "canvas.png"

    def _empty(self) -> dict:
        s = self.bridge.settings
        return {"exists": False, "title": "To-do", "categories": [], "style": s.todo_style,
                "render_mode": s.todo_render_mode, "source": "list", "revision": 0, "updated_at": None,
                "background_style": None, "stale_tv_copies": [], "boxes": [], "box_done": [], "canvas_size": None,
                "image": {"revision": 0, "status": "none", "error": None, "updated_at": None}}

    def _load(self) -> dict:
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
            return {**self._empty(), **data}
        except (OSError, ValueError):
            return self._empty()

    def _save(self) -> None:
        tmp = self._state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self._state_file)

    def _ensure_loop(self) -> None:
        loop = asyncio.get_running_loop()
        if loop is not self._loop:  # new event loop (tests): drop tasks and primitives of the old one
            self._loop = loop
            self._cond = asyncio.Condition()
            self._mutate = asyncio.Lock()
            self._worker = None

    # ---------- public view ----------
    def view(self) -> dict:
        s = self.state
        img = s["image"]
        status = img["status"]
        if s["exists"] and img.get("revision", 0) < s["revision"] and status != "error":
            status = "rendering"
        return {
            "exists": s["exists"], "title": s["title"], "categories": s["categories"],
            "open_items": sum(1 for c in s["categories"] for i in c["items"] if not i["done"]),
            "render_mode": s["render_mode"], "source": s["source"], "style": s["style"] or None,
            "updated_at": s["updated_at"], "image_status": status, "image_error": img.get("error"),
            "image_updated_at": img.get("updated_at"), "gallery_image_id": TODO_IMAGE_ID if s["exists"] else None,
            "ai_configured": self.ai.configured,
            "image_boxes": self._box_view() if s["source"] == "image" else [],
        }

    def _box_view(self) -> list[dict]:
        s = self.state
        size = s.get("canvas_size")
        if not size or not s.get("boxes"):
            return []
        w, h = size
        label = {it["box"]: f'{c["name"]}: {it["text"]}' for c in s["categories"] for it in c["items"]
                 if it.get("box") is not None}
        done = done_boxes(s)
        return [{"index": i, "x": b[0] / w, "y": b[1] / h, "w": b[2] / w, "h": b[3] / h, "done": i in done,
                 "text": label.get(i)} for i, b in enumerate(s["boxes"])]

    # ---------- operations ----------
    def _check_mode(self, mode: str | None) -> str | None:
        if mode is None:
            return None
        if mode not in MODES:
            raise TodoError("render_mode muss 'hybrid' oder 'ai' sein.")
        if mode == "ai" and not self.ai.configured:
            raise TodoError("Für render_mode 'ai' muss in den Add-on-Optionen openai_api_key gesetzt sein.")
        return mode

    def _touch(self) -> None:
        self.state["exists"] = True
        self.state["revision"] += 1
        self.state["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._save()

    async def set_list(self, categories, title: str | None = None, style: str | None = None,
                       render_mode: str | None = None, display: bool = True) -> dict:
        """Replaces the whole list (new list, new picture)."""
        self._ensure_loop()
        cats = normalise_categories(categories)
        mode = self._check_mode(render_mode)
        async with self._mutate:
            s = self.state
            s["categories"] = cats
            s["title"] = _clean(title, "Titel") if title else (s["title"] if s["exists"] else "To-do")
            if style is not None:
                s["style"] = " ".join(style.split())[:400]
            if mode:
                s["render_mode"] = mode
            elif s["source"] == "image":  # a list of the user's picture becomes a normal list again
                s["render_mode"] = self.bridge.settings.todo_render_mode
            s["source"] = "list"
            s["boxes"], s["box_done"], s["canvas_size"] = [], [], None
            self.canvas_file.unlink(missing_ok=True)
            self._touch()
            self._queue(display=display, full=True)
        return await self._wait()

    async def update(self, changes: list[dict], display: bool = False) -> dict:
        """changes: [{action: add|done|undone|remove|remove_category|rename_category, category, item, new_name}]"""
        self._ensure_loop()
        if not isinstance(changes, list) or not changes:
            raise TodoError("Keine Änderungen übergeben.")
        async with self._mutate:
            ticks_by_addon = self.state["source"] == "image" and bool(self.state.get("boxes"))
            structural = any(isinstance(ch, dict) and ch.get("action") in STRUCTURAL for ch in changes)
            if self.state["source"] == "image" and structural and not self.ai.configured:
                raise TodoError("Einträge hinzufügen oder entfernen geht bei einem eigenen Listenbild nur mit KI "
                                "(openai_api_key). Abhaken geht ohne. Alternativ eine neue Liste anlegen.")
            cats = json.loads(json.dumps(self.state["categories"]))  # apply all or nothing
            described = [(ch.get("action") if isinstance(ch, dict) else None, self._apply(cats, ch)) for ch in changes]
            normalise_categories(cats)  # limits
            self.state["categories"] = cats
            self._touch()
            # with its own ticks the add-on only asks the AI for changes of the entries themselves
            ai_changes = [d for a, d in described if d and (a in STRUCTURAL or not ticks_by_addon)]
            self._queue(display=display, changes=ai_changes)
        return await self._wait()

    async def set_box(self, index: int, done: bool, display: bool = False) -> dict:
        """Ticks a checkbox of the user's picture by its number (web UI click)."""
        self._ensure_loop()
        async with self._mutate:
            s = self.state
            if s["source"] != "image" or not 0 <= index < len(s.get("boxes") or []):
                raise TodoError("Dieses Kästchen gibt es nicht.")
            item = next((it for c in s["categories"] for it in c["items"] if it.get("box") == index), None)
            if item is not None:
                item["done"] = bool(done)
            else:
                marks = set(s.get("box_done") or [])
                (marks.add if done else marks.discard)(index)
                s["box_done"] = sorted(marks)
            self._touch()
            self._queue(display=display)
        return await self._wait()

    def _find_cat(self, cats: list[dict], name: str | None, create: bool = False) -> dict | None:
        if not name:
            return None
        for c in cats:
            if _key(c["name"]) == _key(name):
                return c
        if create:
            c = {"name": _clean(name, "Kategoriename"), "items": []}
            cats.append(c)
            return c
        raise TodoError(f'Kategorie "{name}" gibt es nicht. Vorhanden: ' + ", ".join(c["name"] for c in cats))

    def _find_item(self, cats: list[dict], cat_name: str | None, text: str) -> tuple[dict, dict]:
        scope = [self._find_cat(cats, cat_name)] if cat_name else cats
        hits = [(c, i) for c in scope for i in c["items"] if _key(i["text"]) == _key(text)]
        if not hits:  # forgiving: unique partial match ("Butter" for "Butter (Kerrygold)")
            hits = [(c, i) for c in scope for i in c["items"] if _key(text) in _key(i["text"])]
        if not hits:
            raise TodoError(f'Eintrag "{text}" nicht gefunden' + (f' in "{cat_name}".' if cat_name else "."))
        if len({id(i) for _, i in hits}) > 1 and len({_key(c["name"]) for c, _ in hits}) > 1:
            raise TodoError(f'"{text}" steht in mehreren Kategorien ({", ".join(c["name"] for c, _ in hits)}); '
                            "bitte category angeben.")
        return hits[0]

    def _apply(self, cats: list[dict], ch: dict) -> str | None:
        if not isinstance(ch, dict):
            raise TodoError("Jede Änderung braucht action.")
        action = ch.get("action")
        cat_name = ch.get("category")
        item = ch.get("item")
        if action == "add":
            cat_name = _clean(cat_name, "category")
            new_section = not any(_key(x["name"]) == _key(cat_name) for x in cats)
            c = self._find_cat(cats, cat_name, create=True)
            text = _clean(item, "item")
            if any(_key(i["text"]) == _key(text) for i in c["items"]):
                for i in c["items"]:
                    if _key(i["text"]) == _key(text) and i["done"]:
                        i["done"] = False
                        return f'Un-cross "{i["text"]}" in section "{c["name"]}" (it is open again)'
                return None
            c["items"].append({"text": text, "done": False})
            if new_section:
                return f'Add a new section "{c["name"]}" with the open entry "{text}"'
            return f'Add the open entry "{text}" at the end of section "{c["name"]}"'
        if action in ("done", "undone"):
            c, i = self._find_item(cats, cat_name, _clean(item, "item"))
            want = action == "done"
            if i["done"] == want:
                return None
            i["done"] = want
            return (f'Cross out and tick "{i["text"]}" in section "{c["name"]}"' if want
                    else f'Make "{i["text"]}" in section "{c["name"]}" open again (no line, empty box)')
        if action == "remove":
            c, i = self._find_item(cats, cat_name, _clean(item, "item"))
            c["items"].remove(i)
            return f'Remove the entry "{i["text"]}" from section "{c["name"]}" completely'
        if action == "remove_category":
            c = self._find_cat(cats, _clean(cat_name, "category"))
            cats.remove(c)
            return f'Remove the whole section "{c["name"]}"'
        if action == "rename_category":
            c = self._find_cat(cats, _clean(cat_name, "category"))
            new = _clean(ch.get("new_name"), "new_name")
            old, c["name"] = c["name"], new
            return f'Rename the section heading "{old}" to "{new}"'
        if action == "clear_done":
            scope = [self._find_cat(cats, cat_name)] if cat_name else cats
            gone = [(c["name"], i["text"]) for c in scope for i in c["items"] if i["done"]]
            for c in scope:
                c["items"] = [i for i in c["items"] if not i["done"]]
            return ("Remove these done entries completely: " + ", ".join(f'"{t}" ({n})' for n, t in gone)) if gone else None
        raise TodoError("action muss add, done, undone, remove, remove_category, rename_category oder clear_done sein.")

    async def restyle(self, style: str | None = None, render_mode: str | None = None, display: bool = True) -> dict:
        """New look: new AI background (hybrid) or a completely new AI picture (ai)."""
        self._ensure_loop()
        mode = self._check_mode(render_mode)
        async with self._mutate:
            if not self.state["exists"]:
                raise TodoError("Es gibt noch keine Todo-Liste.")
            if style is not None:
                self.state["style"] = " ".join(style.split())[:400]
            if mode:
                self.state["render_mode"] = mode
            self.state["source"] = "list"
            self.state["boxes"], self.state["box_done"], self.state["canvas_size"] = [], [], None
            self.canvas_file.unlink(missing_ok=True)
            self._touch()
            self._queue(display=display, full=True, background=True)
        return await self._wait()

    async def import_image(self, data: bytes, title: str | None = None, display: bool = True,
                           categories: list | None = None) -> dict:
        """A picture of a list, shown as it is. The add-on finds the checkboxes itself and draws the ticks.
        Which entry belongs to which box comes from `categories` (e.g. read by ChatGPT in the chat), else from
        the configured AI; without either the boxes can still be ticked by number in the web UI."""
        self._ensure_loop()
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception:  # noqa: BLE001
            raise imaging.ImageError("Die Datei ist kein lesbares Bild.") from None
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "PNG")
        png = buf.getvalue()
        boxes = await asyncio.to_thread(todo_boxes.find_boxes, png)
        read_title = None
        if categories:
            cats = normalise_categories(categories)
        elif self.ai.configured:
            result = await self.ai.read_list(data)
            cats = normalise_categories(result.get("categories") or [])
            read_title = result.get("title")
        elif boxes:
            cats = []
        else:
            raise TodoError("Im Bild wurden keine Kästchen gefunden. Zum Auslesen der Einträge die Liste im Chat "
                            "mitgeben oder openai_api_key setzen.")
        async with self._mutate:
            # a new version of the same list keeps what was already done (same entry in the same section)
            old = {(_key(c["name"]), _key(it["text"])) for c in self.state["categories"] for it in c["items"]
                   if it["done"]} if self.state["exists"] else set()
            kept = 0
            for c in cats:
                for it in c["items"]:
                    if not it["done"] and (_key(c["name"]), _key(it["text"])) in old:
                        it["done"] = True
                        kept += 1
            todo_boxes.assign(cats, boxes)
            self.canvas_file.write_bytes(png)
            s = self.state
            s["categories"] = cats
            s["title"] = _clean(title or read_title or "To-do", "Titel")
            s["source"] = "image"
            s["render_mode"] = "ai"
            s["boxes"], s["box_done"], s["canvas_size"] = boxes, [], list(img.size)
            self._touch()
            self._queue(display=display)  # no change: the picture is shown as handed in
        _LOGGER.info("Todo: Listenbild übernommen, %d Kästchen erkannt, %d Einträge zugeordnet, %d Haken übernommen",
                     len(boxes), sum(1 for c in cats for it in c["items"] if it.get("box") is not None), kept)
        out = await self._wait()
        out["boxes_found"] = len(boxes)
        out["done_kept_from_previous_list"] = kept
        out["boxes_assigned"] = sum(1 for c in cats for it in c["items"] if it.get("box") is not None)
        return out

    async def show(self) -> dict:
        self._ensure_loop()
        if not self.state["exists"]:
            raise TodoError("Es gibt noch keine Todo-Liste.")
        if self.bridge.store.get(TODO_IMAGE_ID) is None or self._done_rev < self.state["revision"]:
            async with self._mutate:
                if self._done_rev >= self.state["revision"]:
                    self._touch()  # picture missing (e.g. deleted in the gallery): draw it again
                self._queue(display=True)
            return await self._wait()
        await self.bridge.display(TODO_IMAGE_ID)
        await self._purge_stale()
        return self.view()

    async def clear(self) -> dict:
        """Deletes the list, the gallery picture and its copies on the TV."""
        self._ensure_loop()
        async with self._mutate:
            stale = list(self.state.get("stale_tv_copies") or [])
            stale += [c["content_id"] for c in self.bridge.store.copies(TODO_IMAGE_ID)]
            self.bridge.store.delete(TODO_IMAGE_ID)
            for f in (self.canvas_file, self.background_file, self.current_file):
                f.unlink(missing_ok=True)
            self.state = self._empty()
            self.state["stale_tv_copies"] = stale
            self._save()
            self._done_rev = 0
        await self._purge_stale()
        return self.view()

    # ---------- rendering ----------
    def _queue(self, display: bool = False, changes: list[str] | None = None, full: bool = False,
               background: bool = False) -> None:
        p = self._pending
        p["display"] = p["display"] or display
        p["full"] = p["full"] or full
        p["background"] = p["background"] or background
        p["changes"].extend(changes or [])
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run())

    async def _wait(self) -> dict:
        target = self.state["revision"]
        try:
            async with self._cond:
                await asyncio.wait_for(self._cond.wait_for(lambda: self._done_rev >= target), self.wait)
        except TimeoutError:
            pass
        out = self.view()
        out["note"] = ("Das Bild wird noch erzeugt und erscheint in Kürze." if out["image_status"] == "rendering"
                       else None)
        return out

    async def _run(self) -> None:
        while True:
            async with self._mutate:
                p = self._pending
                if self._done_rev >= self.state["revision"] and not p["display"]:
                    return
                job = dict(p)
                self._pending = {"changes": [], "display": False, "full": False, "background": False}
                snapshot = json.loads(json.dumps(self.state))
            rev = snapshot["revision"]
            self._warning = None
            try:
                await self._render(snapshot, job)
                self.state["image"] = {"revision": rev, "status": "ok", "error": self._warning,
                                       "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            except (AIError, FrameError, imaging.ImageError, OSError) as exc:
                _LOGGER.warning("Todo-Bild: %s", exc)
                self.state["image"] = {**self.state["image"], "revision": rev, "status": "error", "error": str(exc)}
            except Exception as exc:  # noqa: BLE001
                _LOGGER.exception("Todo-Bild fehlgeschlagen")
                self.state["image"] = {**self.state["image"], "revision": rev, "status": "error",
                                       "error": f"Interner Fehler: {type(exc).__name__}"}
            self._save()
            async with self._cond:
                self._done_rev = max(self._done_rev, rev)
                self._cond.notify_all()

    async def _picture(self, s: dict, job: dict) -> tuple[bytes, str]:
        """PNG of the list and the fit mode for the gallery."""
        if s["render_mode"] == "hybrid" and s["source"] == "list":
            bg = None
            want = s["style"] or ""
            if self.ai.configured and (job["background"] or not self.background_file.exists()
                                       or s.get("background_style") != want):
                try:
                    png = await self.ai.generate(background_prompt(want))
                    self.background_file.write_bytes(png)
                    self.state["background_style"] = want
                except AIError as exc:  # the list itself must still get onto the TV
                    self._warning = f"Neuer Hintergrund nicht erzeugt ({exc}); bisheriger bzw. Standard-Hintergrund verwendet."
            if self.background_file.exists() and (self.ai.configured or s.get("background_style") == want):
                bg = Image.open(io.BytesIO(self.background_file.read_bytes()))
            png = await asyncio.to_thread(todo_render.render, s, bg)
            return png, "crop"
        canvas = self.canvas_file.read_bytes() if self.canvas_file.exists() else None
        ticks_by_addon = s["source"] == "image" and bool(s.get("boxes"))
        if canvas is not None and not job["full"] and not job["changes"]:
            png = canvas  # nothing changed in the picture itself (fresh import, ticks, display)
        else:
            if not self.ai.configured:
                raise AIError("Für diese Änderung ist die KI nötig: openai_api_key in den Add-on-Optionen setzen.")
            if canvas is None or job["full"]:
                png = await self.ai.generate(full_prompt(s))
            elif ticks_by_addon:
                png = await self.ai.edit(canvas, boxes_edit_prompt(s, job["changes"]))
            else:
                png = await self.ai.edit(canvas, edit_prompt(s, job["changes"]))
            self.canvas_file.write_bytes(png)
            if ticks_by_addon:  # new entries, new boxes: find them again and match them to the list
                boxes = await asyncio.to_thread(todo_boxes.find_boxes, png)
                for target in (s, self.state):
                    todo_boxes.assign(target["categories"], boxes)
                    target["boxes"], target["box_done"] = boxes, []
                    target["canvas_size"] = list(Image.open(io.BytesIO(png)).size)
        if ticks_by_addon:
            png = await asyncio.to_thread(todo_boxes.draw_ticks, png, s["boxes"], done_boxes(s))
        self.current_file.write_bytes(png)
        return png, "fit"

    async def _render(self, s: dict, job: dict) -> None:
        b = self.bridge
        png, mode = await self._picture(s, job)
        prepared = await asyncio.to_thread(imaging.prepare, png, mode)
        old = b.store.get(TODO_IMAGE_ID)
        record = ImageRecord(
            id=TODO_IMAGE_ID, title=GALLERY_TITLE,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            width=prepared.width, height=prepared.height, source_width=prepared.source_width,
            source_height=prepared.source_height, fit_mode=mode, original_name="todo.png",
            size_bytes=len(prepared.jpeg), matte=old.matte if old else "none",
        )
        b.store.image_path(TODO_IMAGE_ID).write_bytes(prepared.jpeg)
        b.store.thumb_path(TODO_IMAGE_ID).write_bytes(prepared.thumb)
        b.store.upsert(record)

        # the TV copies show the old list now: forget them and delete them once the new one is up
        old_copies = [c["content_id"] for c in b.store.copies(TODO_IMAGE_ID)]
        showing = False
        try:
            current = ((await b.frame.status()).get("current") or {}).get("content_id")
            showing = bool(current) and current in old_copies + self.state.get("stale_tv_copies", [])
        except FrameError:
            pass
        for cid in old_copies:
            b.store.forget_copy(cid)
        self.state["stale_tv_copies"] = list(dict.fromkeys(self.state.get("stale_tv_copies", []) + old_copies))
        self._save()

        if job["display"] or showing:
            await b.display(TODO_IMAGE_ID, art_mode=job["display"])
        else:
            try:  # upload ahead, so showing the list later is instant
                rec = b.store.get(TODO_IMAGE_ID)
                await b._upload_variant(rec)
            except FrameError as exc:
                _LOGGER.info("Todo-Bild nicht vorab hochgeladen (%s), folgt beim Anzeigen", exc)
                return
        await self._purge_stale()

    async def _purge_stale(self) -> None:
        stale = list(self.state.get("stale_tv_copies") or [])
        if not stale:
            return
        keep = []
        try:
            on_tv = {i["content_id"] for i in await self.bridge.frame.list_remote()}
        except FrameError:
            return
        for cid in stale:
            if cid not in on_tv:
                continue
            try:
                await self.bridge.delete_remote(cid)
                _LOGGER.info("Alte Todo-Kopie %s auf dem Fernseher gelöscht", cid)
            except FrameError as exc:
                _LOGGER.warning("Alte Todo-Kopie %s nicht gelöscht: %s", cid, exc)
                keep.append(cid)
        self.state["stale_tv_copies"] = keep
        self._save()
