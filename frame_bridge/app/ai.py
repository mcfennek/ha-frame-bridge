"""Image AI for the to-do picture. OpenAI: Image API for pictures, Responses API to read a list off a photo.

Only plain HTTPS calls via aiohttp, no SDK. The API key comes from the add-on option openai_api_key
(an OpenAI API key with billing; a ChatGPT subscription does not include API usage).
"""
from __future__ import annotations

import base64
import io
import json
import logging
from typing import Any, Protocol

import aiohttp
from PIL import Image

_LOGGER = logging.getLogger(__name__)

API_BASE = "https://api.openai.com/v1"
TIMEOUT_S = 240


class AIError(Exception):
    """Shown to the user as is."""


class AINotConfigured(AIError):
    pass


class ImageAI(Protocol):
    @property
    def configured(self) -> bool: ...
    async def generate(self, prompt: str) -> bytes: ...
    async def edit(self, image: bytes, prompt: str) -> bytes: ...
    async def read_list(self, image: bytes) -> dict[str, Any]: ...


LIST_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "categories"],
    "properties": {
        "title": {"type": "string", "description": "Überschrift der Liste, leer wenn keine erkennbar"},
        "categories": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "items"],
                "properties": {
                    "name": {"type": "string"},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["text", "done"],
                            "properties": {"text": {"type": "string"}, "done": {"type": "boolean"}},
                        },
                    },
                },
            },
        },
    },
}

READ_PROMPT = (
    "Dieses Bild zeigt eine To-do-Liste (z. B. Zettel, Whiteboard oder Grafik). Lies sie vollständig aus: "
    "Überschrift, Kategorien (Abschnitte) und alle Einträge in der gezeigten Reihenfolge. Ein Eintrag gilt als "
    "erledigt (done=true), wenn er durchgestrichen oder abgehakt ist. Übernimm die Schreibweise genau. Gibt es "
    "keine Abschnitte, nutze eine Kategorie mit dem Namen 'Aufgaben'."
)


def _friendly(status: int, msg: str) -> str:
    low = msg.lower()
    if status == 429 and ("credit" in low or "quota" in low or "billing" in low):
        return ("Kein OpenAI-Guthaben: auf platform.openai.com unter Settings → Billing Guthaben aufladen "
                "(bzw. das API-Guthaben des ChatGPT-Abos aktivieren).")
    if status == 429:
        return "OpenAI meldet zu viele Anfragen – bitte in einer Minute erneut versuchen."
    if status == 401:
        return "Der OpenAI-API-Schlüssel ist ungültig (Option openai_api_key prüfen)."
    if status == 403 and "verif" in low:
        return ("Für dieses Bildmodell muss die OpenAI-Organisation verifiziert sein: platform.openai.com → "
                "Settings → Organization → General.")
    if status == 404 and "model" in low:
        return f"Das eingestellte KI-Modell gibt es nicht oder es ist nicht freigeschaltet: {msg[:200]}"
    if "safety" in low or "moderation" in low:
        return "Die KI hat das Bild aus Sicherheitsgründen abgelehnt – anderen Gestaltungswunsch versuchen."
    return f"KI-Anfrage abgelehnt ({status}): {msg[:300]}"


def _png(image: bytes, max_side: int = 2048) -> bytes:
    """The API wants PNG/JPEG/WebP of limited size; normalise once."""
    img = Image.open(io.BytesIO(image)).convert("RGB")
    img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


class OpenAIImageAI:
    def __init__(self, api_key: str, image_model: str, text_model: str, size: str, quality: str,
                 base_url: str = API_BASE):
        self.api_key = (api_key or "").strip()
        self.image_model = image_model
        self.text_model = text_model
        self.size = size
        self.quality = quality
        self.base_url = base_url.rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _require(self) -> None:
        if not self.configured:
            raise AINotConfigured("Keine KI eingerichtet: in den Add-on-Optionen openai_api_key eintragen.")

    async def _post(self, path: str, *, json_body: dict | None = None, form: aiohttp.FormData | None = None) -> dict:
        self._require()
        headers = {"Authorization": f"Bearer {self.api_key}"}
        timeout = aiohttp.ClientTimeout(total=TIMEOUT_S)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.post(f"{self.base_url}{path}", headers=headers, json=json_body, data=form) as r:
                    text = await r.text()
                    if r.status >= 400:
                        try:
                            msg = json.loads(text).get("error", {}).get("message") or text
                        except ValueError:
                            msg = text
                        _LOGGER.warning("OpenAI %s -> %s: %s", path, r.status, msg[:500])
                        raise AIError(_friendly(r.status, msg))
                    return json.loads(text)
        except AIError:
            raise
        except TimeoutError:
            raise AIError("Die KI hat nicht rechtzeitig geantwortet.") from None
        except aiohttp.ClientError as exc:
            raise AIError(f"KI nicht erreichbar: {exc}") from None

    @staticmethod
    def _image_of(res: dict) -> bytes:
        try:
            return base64.b64decode(res["data"][0]["b64_json"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise AIError("Die KI hat kein Bild geliefert.") from None

    async def generate(self, prompt: str) -> bytes:
        res = await self._post("/images/generations", json_body={
            "model": self.image_model, "prompt": prompt, "size": self.size, "quality": self.quality, "n": 1})
        return self._image_of(res)

    async def edit(self, image: bytes, prompt: str) -> bytes:
        form = aiohttp.FormData()
        form.add_field("model", self.image_model)
        form.add_field("prompt", prompt)
        form.add_field("size", "auto")  # keep the aspect of the picture being edited
        form.add_field("quality", self.quality)
        form.add_field("image[]", _png(image), filename="liste.png", content_type="image/png")
        return self._image_of(await self._post("/images/edits", form=form))

    async def read_list(self, image: bytes) -> dict[str, Any]:
        data_url = "data:image/png;base64," + base64.b64encode(_png(image, 1600)).decode()
        res = await self._post("/responses", json_body={
            "model": self.text_model,
            "store": False,  # no stored response object at OpenAI; nothing here needs it later
            "input": [{"role": "user", "content": [
                {"type": "input_text", "text": READ_PROMPT},
                {"type": "input_image", "image_url": data_url},
            ]}],
            "text": {"format": {"type": "json_schema", "name": "todo_list", "schema": LIST_SCHEMA, "strict": True}},
        })
        text = res.get("output_text")
        if not text:
            for item in res.get("output") or []:
                for c in item.get("content") or []:
                    if c.get("type") == "output_text":
                        text = c.get("text")
        try:
            return json.loads(text or "")
        except ValueError:
            raise AIError("Die KI konnte die Liste nicht auslesen.") from None


def ai_from_settings(settings) -> OpenAIImageAI:
    return OpenAIImageAI(settings.openai_api_key, settings.ai_image_model, settings.ai_text_model,
                         settings.ai_image_size, settings.ai_image_quality)
