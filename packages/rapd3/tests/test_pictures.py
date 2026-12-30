"""Pictures of crystals and a session's timeline (ADR 0024), with made-up signals."""

import re

import pytest
from fastapi.testclient import TestClient

from rapd3.bus import LocalBus
from rapd3.hub import Hub, open_store
from rapd3.hub.api import API, make_app
from rapd3.hub.dispatch import Dispatcher
from rapd3.ids import new_id
from rapd3.picture import MOST_BYTES, NotAPicture, carried, look

ME = {"kind": "person", "id": "u1"}
SENDER = "sender:X"


def jpeg(width=918, height=768, filling=b"\0" * 50) -> bytes:
    """The least that is a JPEG by its headers."""
    frame = b"\x08" + height.to_bytes(2) + width.to_bytes(2) + b"\x01\x01\x11\x00"
    return b"\xff\xd8\xff\xc0" + (len(frame) + 2).to_bytes(2) + frame + filling + b"\xff\xd9"


def png(width=4, height=3) -> bytes:
    size = width.to_bytes(4) + height.to_bytes(4)
    return b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + size + b"\x08\0\0\0\0" + b"\0\0\0\0IEND1234"


@pytest.fixture
def hub(stubs):
    store = open_store()
    ticks = iter(range(10_000))
    clock = lambda: f"2026-12-24T12:{(n := next(ticks)) // 60:02d}:{n % 60:02d}.000+00:00"  # noqa: E731
    yield Hub(store, pipelines=lambda n: stubs[n], clock=clock)
    store.close()


@pytest.fixture
def session(hub):
    group = hub.records.create("group", {"group_name": "mine"}, by=ME).id
    return hub.records.create("session", {"group_id": group, "beamline": "X"}, by=ME).id


def picture(ref="r1", at="17:00:00", content=None, **extra) -> dict:
    body = {
        "record_id": ref,
        "beamline": "X",
        "taken_at": f"2026-12-24T{at}.000Z",
        "action": "run",
        "kind": "run",
        "omega": 45.0,
        "um_per_px": [2.5, 2.5],
        "beam_px": [459.0, 384.0],
    }
    return body | carried(jpeg() if content is None else content) | extra


def data(ref="r1", at="17:00:01", state="complete", **extra) -> dict:
    return {
        "state": state,
        "kind": "run",
        "storage": "d",
        "files": [f"{ref}{extra.get('point', '')}.nxs"],
        "sender_ref": ref,
        "beamline": "X",
        "source_ids": {"detector": f"{ref}{extra.get('point', '')}"},
    } | extra


def signalled(hub, at, body) -> None:
    clock, hub.clock = hub.clock, lambda: f"2026-12-24T{at}.000+00:00"
    hub.receive_signal(body, sender=SENDER)
    hub.clock = clock


def timeline(hub, session_id, **asked):
    client = TestClient(make_app(hub, site=None), base_url=f"http://127.0.0.1{API}/")
    got = client.get(f"sessions/{session_id}/timeline", params=asked)
    assert got.status_code == 200, got.text
    return got.json()["crystals"]


# The picture itself


def test_a_picture_is_known_by_its_own_headers():
    assert vars(look(jpeg())) == {"media_type": "image/jpeg", "width": 918, "height": 768}
    assert vars(look(png())) == {"media_type": "image/png", "width": 4, "height": 3}


@pytest.mark.parametrize(
    "content, why",
    [
        (b"", "empty"),
        (b"<svg onload='x'/>", "neither"),
        (b"GIF89a" + b"\0" * 40, "neither"),
        (jpeg()[:-3], "cut short"),
        (png()[:-8], "cut short"),
        (b"\xff\xd8\xff\xd9", "no size"),
        (b"\xff\xd8\xff\xda" + b"\0" * 40 + b"\xff\xd9", "no size"),
        (jpeg(width=0), "pixels"),
        (jpeg(width=60_000), "pixels"),
        (jpeg(filling=b"\0" * MOST_BYTES), "larger"),
    ],
)
def test_what_is_not_a_picture_is_refused(content, why):
    with pytest.raises(NotAPicture, match=why):
        look(content)


# Taking them in


def test_a_picture_is_kept_and_given_back_as_it_was(hub, session):
    done = hub.pictures.receive(picture(session_id=session), sender=SENDER)
    assert done.startswith("new picture")
    client = TestClient(make_app(hub, site=None), base_url=f"http://127.0.0.1{API}/")
    (listed,) = client.get("pictures").json()["pictures"]
    assert (listed["width"], listed["height"], listed["omega"]) == (918, 768, 45.0)
    got = client.get(f"pictures/{listed['picture_id']}/file")
    assert got.content == jpeg() and got.headers["content-type"] == "image/jpeg"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"pictures/{new_id()}/file").status_code == 404
    event = hub.events_after()[-1]
    assert event["kind"] == "picture.added" and event["session_id"] == session
    assert "content" not in event


def test_a_repeated_picture_changes_nothing(hub, session):
    for _ in range(2):
        hub.pictures.receive(picture(session_id=session), sender=SENDER)
    assert hub.pictures.receive(picture(), sender=SENDER).startswith("dropped")
    assert len(hub.pictures.find()) == 1
    # The points of one record may be taken at the same time
    hub.pictures.receive(picture(point=1), sender=SENDER)
    assert len(hub.pictures.find()) == 2


@pytest.mark.parametrize(
    "change, why",
    [
        ({"record_id": None}, "no record_id"),
        ({"record_id": {"$ne": 1}}, "no record_id"),
        ({"taken_at": "yesterday"}, "no time"),
        ({"content": None}, "no picture"),
        ({"content": "%%%"}, "cannot be read"),
        ({"sha256": "0" * 64}, "not those"),
        (carried(b"MZ not a picture"), "neither"),
    ],
)
def test_a_bad_picture_is_refused_and_said(hub, change, why):
    assert why in hub.pictures.receive(picture() | change, sender=SENDER)
    assert hub.pictures.find() == []
    (event,) = hub.events_after()
    assert event["kind"] == "signal.refused" and why in event["reason"]


def test_values_that_make_no_sense_are_left_out(hub):
    odd = {"omega": "north", "um_per_px": [0, 2], "beam_px": [1], "mount_seq": 2.5, "zoom": "nan"}
    hub.pictures.receive(picture(**odd, sample_id={"$gt": ""}), sender=SENDER)
    (kept,) = hub.pictures.find()
    assert [kept.omega, kept.um_per_px, kept.beam_px, kept.mount_seq, kept.zoom] == [None] * 5
    assert kept.sample_id is None


def test_pictures_come_by_the_message_layer_among_the_signals(hub, session, tmp_path):
    bus = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
    for type, body in (
        ("signal.picture", picture(session_id=session)),
        ("signal.picture", {"record_id": 7}),
        ("signal.dataset", data(session_id=session)),
    ):
        bus.add("signals", type, body, sender=SENDER)
    Dispatcher(hub, bus, storages={"results": tmp_path}).tick()
    (crystal,) = timeline(hub, session)
    (one,) = crystal["collections"]
    assert one["processing"]["dataset"]["state"] == "complete" and len(one["pictures"]) == 1
    assert bus.entries("signals") == []


# The timeline


def test_a_picture_and_its_dataset_are_one_whichever_comes_first(hub, session):
    hub.pictures.receive(picture("a", "17:00:00", session_id=session, mount_seq=1), sender=SENDER)
    (crystal,) = timeline(hub, session)
    (early,) = crystal["collections"]
    assert early["processing"] is None and early["recorded"] and early["action"] == "run"
    known = crystal["id"], early["id"]
    signalled(hub, "17:00:05", data("a", session_id=session, mount_seq=1))
    signalled(hub, "17:01:05", data("b", session_id=session, mount_seq=1))
    hub.pictures.receive(picture("b", "17:01:00", session_id=session, mount_seq=1), sender=SENDER)
    (crystal,) = timeline(hub, session)
    assert [(c["processing"] is None, len(c["pictures"])) for c in crystal["collections"]] == [
        (False, 1),
        (False, 1),
    ]
    assert [c["at"][11:19] for c in crystal["collections"]] == ["17:00:00", "17:01:00"]
    # Known by the same ids as before, so that a page keeps its place
    assert (crystal["id"], crystal["collections"][0]["id"]) == known


def test_each_point_has_its_own_picture_and_an_unstarted_one_waits(hub, session):
    of = {"session_id": session, "mount_seq": 4}
    for n in (0, 1):
        hub.pictures.receive(picture("mp", point=n, **of), sender=SENDER)
    signalled(hub, "17:00:30", data("mp", point=0, **of))
    (crystal,) = timeline(hub, session)
    first, second = crystal["collections"]
    assert first["point"] == 0 and first["processing"] and len(first["pictures"]) == 1
    assert second["point"] == 1 and second["processing"] is None
    signalled(hub, "17:00:50", data("mp", point=1, **of))
    (crystal,) = timeline(hub, session)
    assert [(c["point"], len(c["pictures"])) for c in crystal["collections"]] == [(0, 1), (1, 1)]


def test_a_raster_is_shown_by_its_picture_alone(hub, session):
    hub.pictures.receive(picture(session_id=session, action="raster", kind=None), sender=SENDER)
    (crystal,) = timeline(hub, session)
    (one,) = crystal["collections"]
    assert (one["action"], one["recorded"], one["processing"]) == ("raster", False, None)


def test_each_collection_has_a_type_and_every_crystal_a_count_of_them(hub, session):
    of = {"session_id": session, "mount_seq": 1}
    signalled(hub, "17:00:00", data("run", **of))
    signalled(hub, "17:01:00", data("snap", **of, kind="snapshot"))
    signalled(hub, "17:02:00", data("mp", **of, point=0))  # known by its point alone
    for n, (action, kind) in enumerate(
        (
            ("run_multipoint", "run"),
            ("snap_pair", "snapshot"),
            ("scan4d", "run"),
            ("raster", None),
            ("dance", None),
        ),
        3,
    ):
        body = picture(action, f"17:{n:02d}:00", action=action, kind=kind, **of)
        hub.pictures.receive(body, sender=SENDER)
    hub.pictures.receive(
        picture("later", "18:00:00", session_id=session, mount_seq=2), sender=SENDER
    )
    newest, crystal = timeline(hub, session)
    assert [c["type"] for c in crystal["collections"]] == [
        *("run", "snapshot", "multipoint", "multipoint"),
        *("snapshot", "scan4d", "raster", "other"),
    ]
    # Those without their collections too, so that a page can show the whole visit
    newest, crystal = timeline(hub, session, most=1)
    assert newest["types"] == {"run": 1} and crystal["collections"] is None
    assert crystal["types"] == {
        **{"run": 1, "multipoint": 2, "scan4d": 1},
        **{"snapshot": 2, "raster": 1, "other": 1},
    }


def test_crystals_are_told_apart_by_mount_then_by_sample(hub, session):
    group = hub.records.get("session", session).values["group_id"]
    values = {"group_id": group, "sample_name": "lys", "puck_name": "P1", "puck_pos": "3"}
    lys = hub.records.create("sample", values, by=ME).id
    other = hub.records.create("group", {"group_name": "theirs"}, by=ME).id
    values = {"group_id": other, "sample_name": "secret"}
    secret = hub.records.create("sample", values, by=ME).id
    for at, more in (
        ("01:00:00", {}),  # nothing known of it
        ("02:00:00", {"mount_seq": 7, "sample_id": lys}),
        ("02:10:00", {"mount_seq": 7}),
        ("03:00:00", {"mount_seq": 8, "sample_id": lys}),  # the same sample, mounted again
        ("03:10:00", {"sample_id": lys}),  # its mount not said: the sample's own
        ("04:00:00", {"mount_seq": 9, "sample_id": secret}),
        ("04:30:00", {"mount_seq": 8}),  # told of late
    ):
        signalled(hub, at, data(at, session_id=session, **more))
    got = [(c["mount_seq"], c["count"], c["sample_name"]) for c in timeline(hub, session)]
    # A sample of another group is not named to those who see this session
    assert got == [(9, 1, None), (8, 3, "lys"), (7, 2, "lys"), (None, 1, None)]
    assert timeline(hub, session)[1]["puck_pos"] == "3"


def test_a_count_of_mounts_that_starts_again_is_another_crystal(hub, session):
    for day, ref in (("20", "a"), ("24", "b")):
        taken = f"2026-12-{day}T10:00:00Z"
        body = picture(ref, session_id=session, mount_seq=1, taken_at=taken)
        hub.pictures.receive(body, sender=SENDER)
    assert [c["count"] for c in timeline(hub, session)] == [1, 1]


def test_only_the_newest_crystals_come_with_their_collections(hub, session):
    for n in range(5):
        body = picture(f"r{n}", f"1{n}:00:00", session_id=session, mount_seq=n)
        hub.pictures.receive(body, sender=SENDER)
    got = timeline(hub, session, most=2)
    assert [c["mount_seq"] for c in got] == [4, 3, 2, 1, 0]
    assert [c["collections"] is not None for c in got] == [True, True, False, False, False]


def test_a_picture_with_no_session_is_found_by_its_dataset(hub, session):
    signalled(hub, "17:00:05", data("a", session_id=session))
    hub.pictures.receive(picture("a"), sender=SENDER)
    hub.pictures.receive(picture("lost"), sender=SENDER)
    (crystal,) = timeline(hub, session)
    assert len(crystal["collections"][0]["pictures"]) == 1
    client = TestClient(make_app(hub, site=None), base_url=f"http://127.0.0.1{API}/")
    (dataset,) = hub.datasets()
    assert len(client.get(f"datasets/{dataset.id}/pictures").json()) == 1
    assert len(client.get("pictures").json()["pictures"]) == 2


def test_a_member_sees_the_pictures_of_their_sessions_only(hub, session, tmp_path):
    from rapd3.hub.access import Access

    make = lambda kind, **v: hub.records.create(kind, v, by=ME).id  # noqa: E731
    other = make("session", group_id=make("group", group_name="theirs"))
    ada = make("user", user_name="Ada Example")
    group = hub.records.get("session", session).values["group_id"]
    make("membership", user_id=ada, group_id=group)
    signalled(hub, "17:00:05", data("mine2", session_id=session))
    for ref, where in (
        ("mine", {"session_id": session}),
        ("mine2", {}),  # by its dataset's session
        ("theirs", {"session_id": other}),
        ("odd", {"session_id": "mx-1"}),
        ("loose", {}),
    ):
        hub.pictures.receive(picture(ref, **where), sender=SENDER)
    client = TestClient(make_app(hub, site=None, view_as=ada), base_url=f"http://h{API}/")
    ids = {p.record_id: p.id for p in hub.pictures.find()}
    may = {ref: client.get(f"pictures/{i}/file").status_code for ref, i in ids.items()}
    assert may == {"mine": 200, "mine2": 200, "theirs": 403, "odd": 403, "loose": 403}
    assert client.get(f"sessions/{session}/timeline").status_code == 200
    assert client.get(f"sessions/{other}/timeline").status_code == 403
    assert client.get("pictures").status_code == 403
    access = Access(hub)
    events = [e for e in hub.events_after() if e["kind"] == "picture.added"]
    seen = access.events(access.viewer(ada), events)
    assert {e["record_id"] for e in seen} == {"mine", "mine2"}


def test_no_session_gives_no_timeline(hub):
    client = TestClient(make_app(hub, site=None), base_url=f"http://127.0.0.1{API}/")
    assert client.get(f"sessions/{new_id()}/timeline").status_code == 404
    assert re.match("no session", client.get("sessions/a/timeline").json()["detail"])
