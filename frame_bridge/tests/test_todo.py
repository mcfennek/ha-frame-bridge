import io

import pytest
from PIL import Image

from app.ai import AIError
from app.todo import TODO_IMAGE_ID, edit_prompt, normalise_categories
from conftest import make_jpeg


def png(w=2048, h=1152, color=(200, 180, 160)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


class FakeAI:
    def __init__(self, configured=True):
        self.configured = configured
        self.generated: list[str] = []
        self.edits: list[str] = []
        self.reads = 0
        self.fail = False

    async def generate(self, prompt):
        if self.fail:
            raise AIError("KI kaputt")
        self.generated.append(prompt)
        return png()

    async def edit(self, image, prompt):
        assert image[:4] == b"\x89PNG"
        self.edits.append(prompt)
        return png(color=(10, 10, 10))

    async def read_list(self, image):
        self.reads += 1
        return {"title": "Zettel", "categories": [
            {"name": "Einkaufen", "items": [{"text": "Brot", "done": True}, {"text": "Butter", "done": False}]}]}


LIST = {"title": "Wochenende", "categories": [
    {"name": "Einkaufen", "items": [{"text": "Brot", "done": True}, {"text": "Butter"}, {"text": "Milch", "done": True}]},
    {"name": "Aufräumen", "items": [{"text": "Wohnzimmer", "done": True}, {"text": "Bad"}]},
]}


def setup(env, ai=None):
    b = env["bridge"]
    b.ai = ai or FakeAI(configured=False)
    b._todo = None
    return b, env["external"], {"Authorization": f"Bearer {env['settings'].api_token()}"}


def item(view, cat, text):
    c = next(c for c in view["categories"] if c["name"] == cat)
    return next(i for i in c["items"] if i["text"] == text)


def test_hybrid_without_ai_creates_and_shows(env):
    b, e, h = setup(env)
    r = e.put("/api/todo", json=LIST, headers=h)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["image_status"] == "ok" and v["open_items"] == 2 and v["render_mode"] == "hybrid"
    rec = b.store.get(TODO_IMAGE_ID)
    assert rec.title == "Todo-Liste" and (rec.width, rec.height) == (3840, 2160)
    frame = env["frame"]
    assert frame.current == rec.tv_content_id and frame.art_mode is True
    assert e.get("/api/todo/picture", headers=h).headers["content-type"] == "image/jpeg"


def test_update_replaces_tv_copy_and_keeps_one_name(env):
    b, e, h = setup(env)
    e.put("/api/todo", json=LIST, headers=h)
    frame = env["frame"]
    first = frame.current
    r = e.patch("/api/todo", headers=h, json={"changes": [
        {"action": "done", "category": "Einkaufen", "item": "butter"},
        {"action": "add", "category": "Einkaufen", "item": "Aufschnitt"},
        {"action": "add", "category": "Garten", "item": "Rasen mähen"}]})
    assert r.status_code == 200, r.text
    v = r.json()
    assert item(v, "Einkaufen", "Butter")["done"] is True
    assert [c["name"] for c in v["categories"]] == ["Einkaufen", "Aufräumen", "Garten"]
    # the list was showing: the new version is shown, the old one deleted on the TV
    assert frame.current != first and first in frame.deleted and first not in frame.images
    assert b.store.get(TODO_IMAGE_ID).tv_content_id == frame.current
    assert len([i for i in b.store.list() if i.title == "Todo-Liste"]) == 1


def test_update_while_other_picture_shows_stays_in_background(env):
    b, e, h = setup(env)
    e.put("/api/todo", json=LIST, headers=h)
    frame = env["frame"]
    other = frame.current
    frame.current = None
    rec, _ = __import__("asyncio").run(b.add_image(make_jpeg(), "a.jpg", "Bild", display=False))
    frame.current = "MY_OTHER"
    frame.images["MY_OTHER"] = b"x"
    e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "item": "Bad"}]})
    assert frame.current == "MY_OTHER"  # not switched
    new = b.store.get(TODO_IMAGE_ID).tv_content_id
    assert new and new in frame.images and other in frame.deleted  # uploaded ahead, old copy gone
    e.patch("/api/todo", headers=h, json={"changes": [{"action": "undone", "item": "Bad"}], "display": True})
    assert frame.current == b.store.get(TODO_IMAGE_ID).tv_content_id


def test_errors_are_clear(env):
    b, e, h = setup(env)
    e.put("/api/todo", json={"categories": [{"name": "A", "items": [{"text": "Bad"}]},
                                            {"name": "B", "items": [{"text": "Bad"}]}]}, headers=h)
    r = e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "item": "Bad"}]})
    assert r.status_code == 422 and "mehreren" in r.json()["detail"]
    r = e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "category": "X", "item": "Bad"}]})
    assert r.status_code == 422 and "Kategorie" in r.json()["detail"]
    r = e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "category": "A", "item": "Bad"},
                                                          {"action": "fly"}]})
    assert r.status_code == 422
    assert item(e.get("/api/todo", headers=h).json(), "A", "Bad")["done"] is False  # all or nothing
    r = e.put("/api/todo", headers=h, json={**LIST, "render_mode": "ai"})
    assert r.status_code == 422 and "openai_api_key" in r.json()["detail"]


def test_hybrid_with_ai_background_generated_once(env):
    ai = FakeAI()
    b, e, h = setup(env, ai)
    e.put("/api/todo", json={**LIST, "style": "Kreidetafel"}, headers=h)
    assert len(ai.generated) == 1 and "Kreidetafel" in ai.generated[0] and "no text" in ai.generated[0]
    e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "item": "Bad"}]})
    assert len(ai.generated) == 1 and not ai.edits  # ticking costs nothing
    e.post("/api/todo/restyle", headers=h, json={"style": "Sommerwiese"})
    assert len(ai.generated) == 2 and "Sommerwiese" in ai.generated[1]


def test_background_failure_still_shows_list(env):
    ai = FakeAI()
    ai.fail = True
    b, e, h = setup(env, ai)
    v = e.put("/api/todo", json=LIST, headers=h).json()
    assert v["image_status"] == "ok" and "Hintergrund" in v["image_error"]
    assert env["frame"].current == b.store.get(TODO_IMAGE_ID).tv_content_id


def test_ai_mode_generates_then_edits(env):
    ai = FakeAI()
    b, e, h = setup(env, ai)
    v = e.put("/api/todo", json={**LIST, "render_mode": "ai"}, headers=h).json()
    assert v["image_status"] == "ok"
    assert len(ai.generated) == 1 and "Wohnzimmer" in ai.generated[0] and "[x] Brot" in ai.generated[0]
    e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "item": "Butter"},
                                                      {"action": "add", "category": "Einkaufen", "item": "Aufschnitt"}]})
    assert len(ai.generated) == 1 and len(ai.edits) == 1
    assert 'Cross out and tick "Butter"' in ai.edits[0] and 'Add the open entry "Aufschnitt"' in ai.edits[0]


def test_import_picture_shows_it_and_edits_later(env):
    ai = FakeAI()
    b, e, h = setup(env, ai)
    r = e.post("/api/todo/image", headers=h, files={"file": ("zettel.png", png(1200, 1600), "image/png")})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["source"] == "image" and v["render_mode"] == "ai" and v["title"] == "Zettel"
    assert ai.reads == 1 and not ai.generated and not ai.edits  # shown exactly as handed in
    assert b.store.get(TODO_IMAGE_ID).fit_mode == "fit"
    e.patch("/api/todo", headers=h, json={"changes": [{"action": "add", "category": "Einkaufen", "item": "Käse"}]})
    assert len(ai.edits) == 1 and not ai.generated


def test_import_needs_ai(env):
    b, e, h = setup(env)
    r = e.post("/api/todo/image", headers=h, files={"file": ("z.png", png(), "image/png")})
    assert r.status_code == 422


def test_random_never_picks_the_list(env):
    b, e, h = setup(env)
    e.put("/api/todo", json=LIST, headers=h)
    with pytest.raises(LookupError):
        __import__("asyncio").run(b.display_random())


def test_clear_deletes_everything(env):
    b, e, h = setup(env)
    e.put("/api/todo", json=LIST, headers=h)
    cid = b.store.get(TODO_IMAGE_ID).tv_content_id
    v = e.delete("/api/todo", headers=h).json()
    assert v["exists"] is False and b.store.get(TODO_IMAGE_ID) is None and cid in env["frame"].deleted


def test_tv_offline_keeps_list_and_cleans_up_later(env):
    b, e, h = setup(env)
    e.put("/api/todo", json=LIST, headers=h)
    frame = env["frame"]
    old = frame.current
    frame.fail = True
    v = e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "item": "Bad"}]}).json()
    assert item(v, "Aufräumen", "Bad")["done"] is True
    frame.fail = False
    v = e.post("/api/todo/display", headers=h).json()
    assert frame.current == b.store.get(TODO_IMAGE_ID).tv_content_id != old and old in frame.deleted


def test_mcp_tools(env):
    b, e, h = setup(env)

    def call(name, args=None):
        r = e.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                            "params": {"name": name, "arguments": args or {}}})
        return r.json()["result"]

    res = call("set_todo_list", {"title": "Haus", "categories": [{"name": "Einkaufen", "items": [{"text": "Brot"}]}]})
    assert res["isError"] is False and res["structuredContent"]["open_items"] == 1
    res = call("update_todo_list", {"changes": [{"action": "done", "item": "Brot"}]})
    assert res["structuredContent"]["open_items"] == 0
    res = call("update_todo_list", {"changes": [{"action": "done", "item": "Käse"}]})
    assert res["isError"] is True and "nicht gefunden" in res["content"][0]["text"]
    assert call("get_todo_list")["structuredContent"]["title"] == "Haus"


def test_helpers():
    cats = normalise_categories([{"name": "A", "items": ["x"]}, {"name": "a", "items": [{"text": "y", "done": True}]}])
    assert cats == [{"name": "A", "items": [{"text": "x", "done": False}, {"text": "y", "done": True}]}]
    p = edit_prompt({"title": "T", "categories": cats}, ['Add "z"'])
    assert '- Add "z"' in p and "[x] y" in p


def test_ai_error_reaches_the_ui_as_text(env):
    class Broke(FakeAI):
        async def read_list(self, image):
            raise AIError("Kein OpenAI-Guthaben: aufladen")
    b, e, h = setup(env, Broke())
    r = env["ingress"].post("/api/todo/image", files={"file": ("z.png", png(), "image/png")})
    assert r.status_code == 424 and "Guthaben" in r.json()["detail"]


def test_friendly_openai_errors():
    from app.ai import _friendly
    assert "Guthaben" in _friendly(429, "You have no credits remaining. Add credits")
    assert "ungültig" in _friendly(401, "Incorrect API key provided")
