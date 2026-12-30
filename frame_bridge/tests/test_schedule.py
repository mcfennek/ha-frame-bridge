import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app import schedule as sched_mod
from app.schedule import Scheduler, ScheduleStore
from conftest import make_jpeg

BERLIN = ZoneInfo("Europe/Berlin")


def upload(c, **form):
    return c.post("/api/images", files={"file": ("Silvester.jpg", make_jpeg(), "image/jpeg")}, data=form).json()


@pytest.fixture
def sch(env):
    s = Scheduler(env["bridge"], ScheduleStore(env["settings"].db_path))
    s.tz = BERLIN
    env["bridge"].scheduler = s
    return s


SOON = (datetime.now(BERLIN) + timedelta(days=40)).replace(hour=0, minute=0, second=0, microsecond=0)
FUTURE = SOON.strftime("%Y-%m-%dT%H:%M")
LATER = (SOON + timedelta(days=60)).strftime("%Y-%m-%dT12:00")


def at(seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


async def run_for(s, seconds):
    task = asyncio.create_task(s.run_forever())
    await asyncio.sleep(seconds)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


def test_schedule_prepares_copy_without_showing(env, sch):
    c, frame = env["ingress"], env["frame"]
    before = upload(c, display="true")
    img = upload(c, title="Happy New Year 2027")
    r = c.post(f"/api/images/{img['id']}/schedule", json={"at": FUTURE})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["prepared"] is True and body["status"] == "pending"
    assert body["run_at"] == SOON.isoformat() and body["run_at_text"] == SOON.strftime("%d.%m.%Y 00:00")
    assert frame.current == before["tv_content_id"]  # nothing changed on the TV yet
    assert len(frame.images) == 2  # but the picture is already there
    lst = c.get("/api/schedules").json()
    assert lst["time_zone"] == "Europe/Berlin" and lst["schedules"][0]["title"] == "Happy New Year 2027"


def test_runs_on_time_without_upload(env, sch):
    c, frame = env["ingress"], env["frame"]
    img = upload(c, passepartout="false")
    entry = asyncio.run(sch.add(img["id"], at(1.2)))
    uploads = frame.uploads
    asyncio.run(run_for(sch, 2.5))
    done = sch.store.get(entry["id"])
    assert done["status"] == "done"
    assert frame.current == done["prepared_cid"] and frame.art_mode is True
    assert frame.uploads == uploads  # only selected at the set time


def test_retries_when_tv_is_off_at_the_time(env, sch, monkeypatch):
    monkeypatch.setattr(sched_mod, "RETRY_EVERY", 0.3)
    c, frame = env["ingress"], env["frame"]
    img = upload(c)
    entry = asyncio.run(sch.add(img["id"], at(0.5)))

    async def scenario():
        frame.fail = True
        task = asyncio.create_task(sch.run_forever())
        await asyncio.sleep(1.2)
        assert sch.store.get(entry["id"])["status"] == "pending"
        frame.fail = False  # TV comes back
        await asyncio.sleep(1.0)
        task.cancel()

    asyncio.run(scenario())
    assert sch.store.get(entry["id"])["status"] == "done"


def test_gives_up_after_grace(env, sch, monkeypatch):
    monkeypatch.setattr(sched_mod, "RETRY_EVERY", 0.2)
    monkeypatch.setattr(sched_mod, "GRACE", timedelta(seconds=0.8))
    c, frame = env["ingress"], env["frame"]
    img = upload(c)
    entry = asyncio.run(sch.add(img["id"], at(0.3)))
    frame.fail = True
    asyncio.run(run_for(sch, 2.0))
    e = sch.store.get(entry["id"])
    assert e["status"] == "failed" and "nicht erreichbar" in e["error"]


def test_tv_unreachable_when_scheduling_still_schedules(env, sch):
    c, frame = env["ingress"], env["frame"]
    img = upload(c)
    frame.fail = True
    r = c.post(f"/api/images/{img['id']}/schedule", json={"at": FUTURE}).json()
    assert r["status"] == "pending" and r["prepared"] is False and "Noch nicht" in r["error"]


def test_missed_while_down_is_not_run_late(env, sch):
    c, frame = env["ingress"], env["frame"]
    img = upload(c)
    entry = sch.store.add(img["id"], datetime.now(timezone.utc) - timedelta(hours=1))
    asyncio.run(run_for(sch, 0.3))
    assert sch.store.get(entry["id"])["status"] == "missed"
    assert frame.current is None


def test_validation_cancel_and_delete(env, sch):
    c = env["ingress"]
    img = upload(c)
    assert c.post(f"/api/images/{img['id']}/schedule", json={"at": "2020-01-01T00:00"}).status_code == 422
    assert c.post(f"/api/images/{img['id']}/schedule", json={"at": "morgen"}).status_code == 422
    assert c.post(f"/api/images/{img['id']}/schedule", json={"at": "2200-01-01T00:00"}).status_code == 422
    assert c.post(f"/api/images/{'0' * 32}/schedule", json={"at": FUTURE}).status_code == 404

    a = c.post(f"/api/images/{img['id']}/schedule", json={"at": FUTURE}).json()
    assert c.delete(f"/api/schedules/{a['id']}").status_code == 204
    assert c.delete(f"/api/schedules/{a['id']}").status_code == 404
    b = c.post(f"/api/images/{img['id']}/schedule", json={"at": LATER}).json()
    c.delete(f"/api/images/{img['id']}")
    assert sch.store.get(b["id"])["status"] == "cancelled"


def test_external_api_needs_token(env, sch):
    e = env["external"]
    assert e.get("/api/schedules").status_code == 401
    tok = {"Authorization": f"Bearer {env['settings'].api_token()}"}
    assert e.get("/api/schedules", headers=tok).status_code == 200


def test_naive_time_is_home_assistant_zone(sch):
    assert sch.parse_time("2027-01-01T00:00").utcoffset() == timedelta(hours=1)
    assert sch.parse_time("2027-07-01T00:00").utcoffset() == timedelta(hours=2)
    assert sch.parse_time("2026-12-31T23:00:00Z").astimezone(BERLIN).hour == 0
