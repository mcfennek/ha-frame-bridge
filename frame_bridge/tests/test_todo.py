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


# ---------- a user's picture of a list: the add-on ticks the boxes itself ----------
FONT = __import__("pathlib").Path(__file__).resolve().parents[1] / "app" / "fonts" / "Inter-Regular.otf"


def list_picture(cards=(("Einkaufen", ["Brot", "Butter", "Milch"]), ("Garten", ["Rasen", "Hecke"])),
                 ticked=()) -> bytes:
    from PIL import ImageDraw, ImageFont
    im = Image.new("RGB", (1672, 941), (250, 246, 238))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(str(FONT), 34)
    for ci, (name, items) in enumerate(cards):
        x0 = 80 + ci * 560
        d.rounded_rectangle((x0 - 30, 120, x0 + 480, 700), 30, outline=(120, 160, 200), width=4)
        d.text((x0, 150), name, font=f, fill=(30, 30, 30))
        for i, text in enumerate(items):
            y = 260 + i * 90
            d.rectangle((x0, y, x0 + 32, y + 32), outline=(25, 25, 25), width=3)
            if text in ticked:  # already ticked in the picture: no empty box any more
                d.line((x0 + 4, y + 16, x0 + 14, y + 28, x0 + 40, y - 8), fill=(30, 140, 60), width=8)
            d.text((x0 + 60, y - 4), text, font=f, fill=(25, 25, 25))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def green_at(b, box) -> bool:
    im = Image.open(b.todo.current_file).convert("RGB")
    x, y, w, h = box[:4]
    px = [im.getpixel((int(x + w * dx), int(y + h * dy))) for dx in (0.3, 0.42, 0.6) for dy in (0.7, 0.9, 0.45)]
    return any(g > r + 40 and g > bl + 20 for r, g, bl in px)


def test_boxes_found_in_reading_order():
    from app.todo_boxes import card_sizes, find_boxes
    boxes = find_boxes(list_picture())
    assert len(boxes) == 5 and card_sizes(boxes) == [3, 2]
    assert boxes[0][0] < boxes[3][0]  # first card first


def test_picture_with_list_from_chat_ticks_without_ai(env):
    ai = FakeAI(configured=False)
    b, e, h = setup(env, ai)
    cats = [{"name": "Einkaufen", "items": [{"text": "Brot"}, {"text": "Butter"}, {"text": "Milch"}]},
            {"name": "Garten", "items": [{"text": "Rasen"}, {"text": "Hecke"}]}]
    r = e.post("/api/todo/image", headers=h, files={"file": ("liste.png", list_picture(), "image/png")},
               data={"categories": __import__("json").dumps(cats)})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["boxes_found"] == 5 and v["boxes_assigned"] == 5 and v["source"] == "image"
    r = e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "item": "Hecke"}]})
    assert r.status_code == 200, r.text
    st = b.todo.state
    hecke = st["categories"][1]["items"][1]
    assert hecke["done"] and green_at(b, st["boxes"][hecke["box"]])
    assert not green_at(b, st["boxes"][0])
    assert not ai.generated and not ai.edits and ai.reads == 0
    # undo
    e.patch("/api/todo", headers=h, json={"changes": [{"action": "undone", "item": "Hecke"}]})
    assert not green_at(b, st["boxes"][hecke["box"]])
    # adding needs the AI for a user's picture
    r = e.patch("/api/todo", headers=h, json={"changes": [{"action": "add", "category": "Garten", "item": "Laub"}]})
    assert r.status_code == 422 and "KI" in r.json()["detail"]


def test_picture_without_any_list_can_be_ticked_by_click(env):
    b, e, h = setup(env, FakeAI(configured=False))
    v = e.post("/api/todo/image", headers=h, files={"file": ("l.png", list_picture(), "image/png")}).json()
    assert v["categories"] == [] and len(v["image_boxes"]) == 5
    v = e.post("/api/todo/boxes/1", headers=h, json={"done": True}).json()
    assert [bx["done"] for bx in v["image_boxes"]] == [False, True, False, False, False]
    assert green_at(b, b.todo.state["boxes"][1])
    assert e.get("/api/todo/canvas", headers=h).headers["content-type"] == "image/png"
    assert e.post("/api/todo/boxes/9", headers=h, json={"done": True}).status_code == 422


def test_picture_entries_added_by_ai_keep_own_ticks(env):
    class EditAI(FakeAI):
        async def edit(self, image, prompt):
            self.edits.append(prompt)
            return list_picture((("Einkaufen", ["Brot", "Butter", "Milch"]), ("Garten", ["Rasen", "Hecke", "Laub"])))
    ai = EditAI()
    b, e, h = setup(env, ai)
    cats = [{"name": "Einkaufen", "items": ["Brot", "Butter", "Milch"]}, {"name": "Garten", "items": ["Rasen", "Hecke"]}]
    e.post("/api/todo/image", headers=h, files={"file": ("l.png", list_picture(), "image/png")},
           data={"categories": __import__("json").dumps(cats)})
    e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "item": "Brot"},
                                                      {"action": "add", "category": "Garten", "item": "Laub"}]})
    assert len(ai.edits) == 1 and "Keep ALL checkboxes empty" in ai.edits[0] and "Brot" not in ai.edits[0].split("\n")[1]
    st = b.todo.state
    assert len(st["boxes"]) == 6 and st["categories"][1]["items"][2]["box"] == 5
    assert green_at(b, st["boxes"][0])  # Brot ticked by the add-on on the new picture


def test_mcp_import_with_categories(env):
    b, e, h = setup(env)

    async def fake_fetch(url, max_bytes):
        return list_picture(), "image/png"
    b.fetch = fake_fetch
    r = e.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "import_todo_image", "arguments": {
            "image": {"download_url": "https://files.oaiusercontent.com/x", "file_id": "x"},
            "categories": [{"name": "Einkaufen", "items": [{"text": "Brot"}, {"text": "Butter"}, {"text": "Milch"}]},
                           {"name": "Garten", "items": [{"text": "Rasen"}, {"text": "Hecke"}]}]}}}).json()["result"]
    assert r["isError"] is False, r
    assert r["structuredContent"]["boxes_assigned"] == 5 and "image_boxes" not in r["structuredContent"]


def test_gallery_download(env):
    import asyncio
    b = env["bridge"]
    rec, _ = asyncio.run(b.add_image(make_jpeg(), "x.jpg", "Herbst / Laub", display=False))
    r = env["ingress"].get(f"/api/images/{rec.id}/file?download=true")
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    cd = r.headers["content-disposition"]
    assert "attachment" in cd and "Herbst%20_%20Laub.jpg" in cd
    assert "attachment" not in env["ingress"].get(f"/api/images/{rec.id}/file").headers.get("content-disposition", "")


def test_items_already_ticked_in_the_picture_are_skipped():
    from app.todo_boxes import assign, find_boxes
    cards = (("Einkaufen", ["Brot", "Butter", "Milch"]), ("Garten", ["Rasen", "Hecke"]), ("Haus", ["Fenster"]))
    png = list_picture(cards, ticked=("Brot", "Butter", "Fenster"))
    boxes = find_boxes(png)
    assert len(boxes) == 3  # Milch, Rasen, Hecke; Haus has no empty box at all
    cats = [{"name": n, "items": [{"text": t, "done": t in ("Brot", "Butter", "Fenster")} for t in items]}
            for n, items in cards]
    assign(cats, boxes)
    box_of = {it["text"]: it.get("box") for c in cats for it in c["items"]}
    assert box_of == {"Brot": None, "Butter": None, "Milch": 0, "Rasen": 1, "Hecke": 2, "Fenster": None}
    assert boxes[0][0] < boxes[1][0]


def test_new_version_of_picture_keeps_done_entries(env):
    import json
    b, e, h = setup(env, FakeAI(configured=False))
    cats = [{"name": "Einkaufen", "items": ["Brot", "Butter", "Milch"]}, {"name": "Garten", "items": ["Rasen", "Hecke"]}]
    e.post("/api/todo/image", headers=h, files={"file": ("l.png", list_picture(), "image/png")},
           data={"categories": json.dumps(cats)})
    e.patch("/api/todo", headers=h, json={"changes": [{"action": "done", "item": "Hecke"}]})
    # new picture from the chat: one more entry, all boxes empty, done states not passed
    pic = list_picture((("Einkaufen", ["Brot", "Butter", "Milch", "Käse"]), ("Garten", ["Rasen", "Hecke"])))
    cats2 = [{"name": "Einkaufen", "items": ["Brot", "Butter", "Milch", "Käse"]}, {"name": "Garten", "items": ["Rasen", "Hecke"]}]
    v = e.post("/api/todo/image", headers=h, files={"file": ("l2.png", pic, "image/png")},
               data={"categories": json.dumps(cats2), "title": "Neu"}).json()
    assert v["boxes_found"] == 6 and v["done_kept_from_previous_list"] == 1 and v["title"] == "Neu"
    st = b.todo.state
    hecke = st["categories"][1]["items"][1]
    assert hecke["done"] and green_at(b, st["boxes"][hecke["box"]])
    assert not green_at(b, st["boxes"][st["categories"][0]["items"][3]["box"]])
