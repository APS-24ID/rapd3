"""Share links (ADR 0023): what they give, and that they give nothing else."""

import copy
import importlib.util
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from rapd3.contract.result import seal
from rapd3.contract.summaries import SUMMARIES
from rapd3.hub.api import API, CONNECTOR_PATHS, OPEN_PATHS, WORKER_PATHS, make_app, make_worker_app
from rapd3.hub.hub import Hub
from rapd3.hub.shares import DOWNLOAD, SHOWN, Limit, shown
from rapd3.hub.sign_in import SignIn
from rapd3.hub.store import open_store
from rapd3.ids import new_id


def _load(name: str):  # importlib mode cannot import one test file from another
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cd = _load("contract_data")
provided = _load("test_sign_in")
PUBLIC, sign_in = provided.PUBLIC, provided.sign_in
ME = {"kind": "person", "id": "u1"}
RULE = {"kind": "rule", "id": "r@1.0"}
# Names a link must never show, put wherever a real result would have them
SECRETS = (
    "secret_crystal",
    "secret-host",
    "secret-worker",
    "secret-group",
    "secret-project",
    "secret-sample",
    "/data/",
    "secret words",
)


@pytest.fixture
def world(stubs, tmp_path):
    store = open_store()
    hub = Hub(store, pipelines=lambda n: stubs[n])
    make = lambda kind, **v: hub.records.create(kind, v, by=ME).id  # noqa: E731
    out = SimpleNamespace(hub=hub, tmp_path=tmp_path)
    out.group = make("group", group_name="secret-group")
    out.session = make("session", group_id=out.group, beamline="X")
    project = make("project", group_id=out.group, project_name="secret-project")
    sample = make("sample", group_id=out.group, project_id=project, sample_name="secret-sample")
    out.ada = make("user", user_name="Ada Example")
    out.membership = make("membership", user_id=out.ada, group_id=out.group)
    out.bob = make("user", user_name="Bob Example")
    out.stan = make("user", user_name="Stan Example", staff=True)
    hub.add_worker("secret-worker")

    def result(n: int, supersedes: str | None = None) -> str:
        """A result on dataset `n`: the same dataset if made again."""
        dataset, _ = hub.add_dataset(
            storage="d",
            key=f"/data/secret_crystal_{n}_master.h5",
            meta={"session_id": out.session, "sample_id": sample, "beamline": "X"},
        )
        job = hub.queue_job(
            pipeline="stub-reduce", dataset_id=dataset.id, requester=RULE, supersedes=supersedes
        )
        hub.start_job(job.id, "secret-worker")
        place = tmp_path / "results" / job.id
        document, files = cd.make_reduce(place, tmp_path / "data" / job.id)
        document |= {"result_id": new_id(), "job_id": job.id, "supersedes": supersedes}
        document["provenance"]["execution"]["worker"] = {
            "id": "secret-worker",
            "host": "secret-host",
        }
        document["provenance"]["execution"]["programs"][0]["command"] = ["mxi", "/data/x"]
        document["blocks"] += [
            {"type": "text", "title": "Note", "text": "secret words"},
            {
                "type": "keyvalue",
                "title": "Run",
                "items": [{"label": "Images", "value": "/data/secret_crystal"}],
            },
            {
                "type": "table",
                "title": "By host",
                "columns": [{"label": "Host"}],
                "rows": [["secret-host"]],
            },
        ]
        document["summary"]["extras"]["mxi.folder"] = "/data/x"
        document["provenance"]["execution"]["programs"].append(
            {"name": "other", "version": "/data/other/1.0", "command": ["other"]}
        )
        document["summary"]["processing"]["images_rejected"] = [
            {"first": 3, "last": 4, "reason": "secret words"}
        ]
        document["summary"]["cell_symmetry"]["pseudo_symmetry"] = "secret words"
        for f in document["files"]:
            f["where"]["path"] = f"{job.id}/{f['where']['path']}"
        done = hub.finish_job(
            job.id, 1, "secret-worker", "succeeded", document=seal(document), files=files
        )
        assert done.state == "succeeded", done.reason
        return done.result_id

    out.make_result = result
    out.result = result(1)
    out.other = result(2)
    out.app = lambda user: make_app(
        hub, site=None, view_as=user, storages={"results": tmp_path / "results"}
    )
    out.client = lambda user: TestClient(out.app(user), base_url=f"http://127.0.0.1{API}/")
    out.member = out.client(out.ada)
    yield out
    store.close()


def share(client, result_id, mode="view", days=30):
    got = client.post(f"results/{result_id}/shares", json={"mode": mode, "days": days})
    assert got.status_code == 201, got.text
    link = got.json()["link"]
    share_id, token = re.fullmatch(r".*/shared/([0-9a-f]{24})#([\w-]{43})", link).groups()
    return share_id, token


def visitor(world, share_id=None, token=None, app=None):
    """Someone with no account, and a link opened if one is given."""
    client = TestClient(app or world.app(world.bob), base_url=f"http://127.0.0.1{API}/")
    if share_id:
        got = client.post(f"shared/{share_id}/open", json={"token": token})
        assert got.status_code == 204, got.text
    return client


def test_a_link_shows_its_result_and_no_names(world):
    opened = visitor(world, *share(world.member, world.result))
    share_id = world.member.get(f"results/{world.result}/shares").json()[0]["share_id"]
    got = opened.get(f"shared/{share_id}")
    assert got.status_code == 200
    seen = got.json()
    assert seen["summary"]["resolution"]["d_high"] == 1.8
    assert seen["summary"]["statistics"]["shells"][2]["cc_half"] == 0.998
    assert seen["summary"]["extras"] == {"mxi.isa": 25.3}
    assert seen["summary"]["processing"]["images_rejected"] == [{"first": 3, "last": 4}]
    assert [b["title"] for b in seen["blocks"]] == ["Overall"]
    assert seen["programs"] == [
        {"name": "mxi", "version": "1.3.5"},
        {"name": "other", "version": None},
    ]
    assert seen["files"] == [] and seen["superseded"] is False
    of = world.hub.result_context(world.result)
    ids = (world.result, of["job"].id, of["dataset"].id, world.session, world.group, world.ada)
    for name in (*SECRETS, *ids, "Ada", "where", "record_hash"):
        assert name not in got.text, name


def test_each_known_summary_is_shared_field_by_field():
    """A new summary version is given its fields here, by someone's choice."""
    assert set(SHOWN) == set(SUMMARIES)
    examples = {
        "reduce/1": cd.REDUCE_SUMMARY,
        "fit-ligand/1": cd.FIT_SUMMARY,
        "characterise/1": cd.CHARACTERISE_SUMMARY,
        "picture-fit/1": {"pictures": [{"label": "secret", "site": 1, "view": 1}]},
    }
    for version, summary in examples.items():
        summary = copy.deepcopy(summary) | {
            "negative": {"reason": "no_signal", "message": "secret words"},
            "new_field": "secret words",
        }
        document = {"question": "q", "summary_version": version, "summary": summary, "files": []}
        seen = shown(document, outcome="negative", superseded=False, mode=DOWNLOAD, private=set())[
            "summary"
        ]
        assert "secret" not in json.dumps(seen) and "apo.cif" not in json.dumps(seen)
        assert "p1" not in json.dumps(seen) and "new_field" not in seen
        assert seen["negative"]["reason"] == "no_signal"
    unknown = {"question": "q", "summary_version": "new/1", "summary": {"a": 1}, "files": []}
    got = shown(unknown, outcome="succeeded", superseded=False, mode=DOWNLOAD, private=set())
    assert got["summary"] == {}
    timed = {"processing": {"timing": {"find": 1.0, "/data/x": 2.0}}}
    named = unknown | {"summary_version": "reduce/1", "summary": timed}
    got = shown(named, outcome="succeeded", superseded=False, mode=DOWNLOAD, private=set())
    assert got["summary"] == {"processing": {"timing": {"find": 1.0}}}


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("I/σ(I)", True),
        ("P 1 2/m 1", True),
        ("CC1/2", True),
        ("6/mmm", True),
        ("read /data/x", False),
        ("~/runs", False),
        ("../x/y", False),
        ("C:\\data", False),
        ("a/b/c.mtz", False),
        ("https://example.org", False),
        ("path=/home", False),
        ("(/srv/x)", False),
    ],
)
def test_a_block_that_names_a_folder_is_left_out(text, kept):
    block = {"type": "keyvalue", "title": "T", "items": [{"label": "L", "value": text}]}
    document = {"question": "q", "summary_version": "new/1", "blocks": [block], "files": []}
    got = shown(document, outcome="succeeded", superseded=False, mode="view", private=set())
    assert bool(got["blocks"]) is kept


def test_only_a_download_link_gives_files_and_only_processed_data(world):
    names = ("merged.mtz", "scaled.mtz", "mxi.log", "report.html", "x_master.h5", "nothing")
    look = share(world.member, world.result)
    client = visitor(world, *look)
    assert {client.get(f"shared/{look[0]}/files/{n}").status_code for n in names} == {404}
    take = share(world.member, world.result, "download")
    client = visitor(world, *take)
    listed = client.get(f"shared/{take[0]}").json()["files"]
    assert [f["role"] for f in listed] == ["merged", "unmerged"]
    codes = [client.get(f"shared/{take[0]}/files/{n}").status_code for n in names]
    assert codes == [200, 200, 404, 404, 404, 404]
    got = client.get(f"shared/{take[0]}/files/merged.mtz")
    assert got.headers["content-disposition"].startswith("attachment")
    assert got.headers["content-type"] == "application/octet-stream"
    assert got.content[:4] == b"MTZ "


def test_a_link_opens_no_other(world):
    """One link's token or cookie is no use at another's address."""
    one = share(world.member, world.result, "download")
    two = share(world.member, world.other, "download")
    client = visitor(world, *one)
    cookie = {"cookie": f"rapd3-share={one[1]}"}
    for path in (f"shared/{two[0]}", f"shared/{two[0]}/files/merged.mtz"):
        assert client.get(path).status_code == 404
        assert client.get(path, headers=cookie).status_code == 404
    assert client.post(f"shared/{two[0]}/open", json={"token": one[1]}).status_code == 404
    assert client.get(f"shared/{one[0]}", headers=cookie).status_code == 200


def _signed(world, **changed):
    provider = provided.FakeProvider()
    sign = SignIn(
        provided.settings(**changed),
        world.hub.store.db,
        http=httpx.Client(transport=httpx.MockTransport(provider.handle)),
    )
    sign.prepare()
    site = world.tmp_path / "site"
    site.mkdir(exist_ok=True)
    (site / "index.html").write_text("<!doctype html><title>rapd3</title>")
    app = make_app(
        world.hub,
        site=site,
        sign_in=sign,
        local_key="local-key-for-tests",
        storages={"results": world.tmp_path / "results"},
    )
    client = TestClient(app, base_url=f"{PUBLIC}{API}/")
    sign_in(TestClient(app, base_url=PUBLIC), provider)  # the flow works
    browser = TestClient(app, base_url=PUBLIC)
    sign_in(browser, provider)
    client.cookies = browser.cookies
    return SimpleNamespace(app=app, client=client, sign=sign, provider=provider)


def test_a_link_reaches_nothing_else_the_hub_has(world):
    """Every address of the hub, asked with a link's token in each way it might be
    given. One added later is refused here unless it is opened by someone's choice."""
    hub = _signed(world)
    share_id, token = share(hub.client, world.result, "download")
    outside = TestClient(hub.app, base_url=PUBLIC)
    ways = (
        {"cookie": f"rapd3-share={token}"},
        {"cookie": f"rapd3-session={token}"},
        {"authorization": f"Bearer {token}"},
    )
    context = world.hub.result_context(world.result)
    ids = {
        "result_id": world.result,
        "dataset_id": context["dataset"].id,
        "job_id": context["job"].id,
        "share_id": share_id,
        "name": "merged.mtz",
        "group_id": world.group,
        "attempt": "1",
        "kind": "sample",
    }
    asked = 0
    for path, methods in hub.app.openapi()["paths"].items():
        if path in OPEN_PATHS:
            continue
        real = re.sub(r"\{([^}]*)\}", lambda m: ids.get(m[1], world.session), path)
        for method in methods:
            for headers in ways:
                got = outside.request(method, real, headers=headers)
                assert got.status_code == 401, f"{method} {real}"
                asked += 1
    assert asked > 150
    for path in ("/openapi.json", "/docs"):
        assert outside.get(API + path, headers=ways[0]).status_code == 401
    # What is open to anyone, in full; the workers' and connectors' take their own tokens
    assert {p.removeprefix(API) for p in OPEN_PATHS} == {
        "/me",
        "/sign-in",
        "/sign-in/callback",
        "/sign-out",
        "/shared/{share_id}",
        "/shared/{share_id}/open",
        "/shared/{share_id}/files/{name}",
        "/health",
        "/join",
        "/jobs/{job_id}/inputs/{name}",
        "/jobs/{job_id}/{attempt}/files/{name}",
        "/connector",
        "/connector/description",
        "/connector/changes",
        "/connector/changes/{change_id}/answer",
        "/connector/records/{kind}",
        "/connector/records/{kind}/{source_id}",
        "/connector/records/{kind}/compare",
    }
    for path in WORKER_PATHS | CONNECTOR_PATHS:
        if path in (f"{API}/health", f"{API}/join"):
            continue
        real = re.sub(r"\{([^}]*)\}", lambda m: ids.get(m[1], world.session), path)
        for method in hub.app.openapi()["paths"][path]:
            for headers in ways:
                got = outside.request(method, real, headers=headers)
                assert got.status_code in (401, 403), f"{method} {real}"
    assert outside.get(f"{API}/me", headers=ways[0]).json()["person"] is None
    assert outside.post(f"{API}/join", json={"token": token}).status_code == 403
    # Nor do the names in an address lead out of it
    for path in ("files/../../../ledger", "files/..%2f..%2fledger", "files/%2e%2e", "open/x", "x"):
        got = outside.get(f"{API}/shared/{share_id}/{path}", headers=ways[0])
        assert got.status_code in (401, 404), path
    assert outside.get(f"{API}/shared/{share_id}", headers=ways[0]).status_code == 200


def test_the_workers_address_opens_no_link(world):
    share_id, token = share(world.member, world.result)
    worker = TestClient(make_worker_app(world.hub), base_url=f"http://127.0.0.1{API}/")
    assert worker.post(f"shared/{share_id}/open", json={"token": token}).status_code == 404
    cookie = {"cookie": f"rapd3-share={token}"}
    assert worker.get(f"shared/{share_id}", headers=cookie).status_code == 404


def test_links_that_do_not_work_all_say_the_same(world):
    ended, expired, stopped = (share(world.member, world.result, days=d) for d in (30, 7, 90))
    client = visitor(world)
    end = world.member.post(f"results/{world.result}/shares/{ended[0]}/end")
    assert end.json()["state"] == "ended"
    real = world.hub.clock
    later = datetime.fromisoformat(real()) + timedelta(days=7, seconds=5)
    world.hub.clock = lambda: later.isoformat(timespec="milliseconds")
    said = {
        client.post(f"shared/{share_id}/open", json={"token": token}).text
        for share_id, token in (
            ended,
            expired,
            (stopped[0], "x" * 43),
            (stopped[0], ""),
            (new_id(), stopped[1]),
            ("not-an-id", stopped[1]),
        )
    }
    assert said == {'{"detail":"this link does not work"}'}
    assert client.get(f"shared/{stopped[0]}").status_code == 404  # no cookie
    states = [s["state"] for s in world.member.get(f"results/{world.result}/shares").json()]
    assert states == ["working", "expired", "ended"]
    visitor(world, *stopped)


def test_an_ended_link_stops_for_whoever_has_it_open(world):
    link = share(world.member, world.result, "download")
    client = visitor(world, *link)
    assert client.get(f"shared/{link[0]}").status_code == 200
    world.client(world.stan).post(f"results/{world.result}/shares/{link[0]}/end")
    assert client.get(f"shared/{link[0]}").status_code == 404
    assert client.get(f"shared/{link[0]}/files/merged.mtz").status_code == 404


def test_a_link_works_only_while_its_maker_may_see_the_result(world):
    link = share(world.member, world.result)
    client = visitor(world, *link)
    world.hub.records.retire("membership", world.membership, by=ME)
    assert client.get(f"shared/{link[0]}").status_code == 404
    listed = world.client(world.stan).get(f"results/{world.result}/shares").json()
    assert [s["state"] for s in listed] == ["stopped"]


def test_whoever_sees_a_result_may_share_it_and_no_one_else(world):
    bob = world.client(world.bob)
    link = share(world.member, world.result)
    path = f"results/{world.result}/shares"
    assert bob.get(path).status_code == 403
    assert bob.post(path, json={"mode": "view"}).status_code == 403
    assert bob.post(f"{path}/{link[0]}/end").status_code == 403
    # nor end a link by way of another result
    assert world.member.post(f"results/{world.other}/shares/{link[0]}/end").status_code == 404
    for bad in ({"mode": "all"}, {"mode": "view", "days": 9999}, {"mode": "view", "by": "x"}, {}):
        assert world.member.post(path, json=bad).status_code == 422
    made = world.member.get(path).json()
    assert made[0]["made_by"] == "Ada Example" and "token" not in json.dumps(made)
    assert world.member.get("me").json()["sharing"] is True


def test_a_hub_that_does_not_know_who_asks_shares_nothing(world):
    link = share(world.member, world.result)
    app = make_app(world.hub, site=None)
    client = TestClient(app, base_url=f"http://127.0.0.1{API}/")
    assert client.get("me").json()["sharing"] is False
    path = f"results/{world.result}/shares"
    assert client.get(path).status_code == 403
    assert client.post(path, json={"mode": "view"}).status_code == 403
    assert client.post(f"shared/{link[0]}/open", json={"token": link[1]}).status_code == 404


def test_with_sign_in_a_person_shares_and_this_machines_key_does_not(world):
    hub = _signed(world)
    assert hub.client.get("me").json()["sharing"] is True
    share_id, token = share(hub.client, world.result)
    path = f"results/{world.result}/shares"
    key = TestClient(hub.app, base_url=f"{PUBLIC}{API}/")
    key.headers["authorization"] = "Bearer local-key-for-tests"
    assert key.get("me").json()["sharing"] is False
    assert key.post(path, json={"mode": "view"}).status_code == 403
    assert key.get(path).status_code == 200
    # another site cannot have a signed-in browser make one
    crossed = hub.client.post(path, json={"mode": "view"}, headers={"origin": "https://x.example"})
    assert crossed.status_code == 403
    outside = visitor(world, share_id, token, app=hub.app)
    assert outside.get(f"shared/{share_id}").status_code == 200
    object.__setattr__(hub.sign.settings, "allow", frozenset({"someone-else"}))
    assert outside.get(f"shared/{share_id}").status_code == 404


def test_the_cookie_is_the_links_own_and_no_script_reads_it(world):
    hub = _signed(world, public_url="https://rapd3.example.org")
    share_id, token = world.hub.shares.make(
        world.result, "view", 7, by={"kind": "person", "id": "person-1", "name": "Ada"}
    )
    client = TestClient(hub.app, base_url="https://rapd3.example.org")
    got = client.post(f"{API}/shared/{share_id.id}/open", json={"token": token})
    cookie = got.headers["set-cookie"]
    assert cookie.startswith("__Secure-rapd3-share=")
    for part in ("HttpOnly", "Secure", "SameSite=strict", f"Path={API}/shared/{share_id.id}"):
        assert part in cookie
    assert client.get(f"{API}/shared/{share_id.id}").status_code == 200


def test_a_shared_page_is_not_indexed_or_named_to_other_sites(world):
    hub = _signed(world)
    share_id, token = share(hub.client, world.result)
    client = TestClient(hub.app, base_url=PUBLIC)
    client.post(f"{API}/shared/{share_id}/open", json={"token": token})
    for path in (f"/shared/{share_id}", f"{API}/shared/{share_id}", f"{API}/shared/x"):
        got = client.get(path)
        assert got.headers["referrer-policy"] == "no-referrer"
        assert "noindex" in got.headers["x-robots-tag"]
        assert got.headers["x-frame-options"] == "DENY"
        assert "rapd3-event-seq" not in got.headers
    assert client.get(f"{API}/shared/{share_id}").headers["cache-control"] == "no-store"
    assert "x-robots-tag" not in client.get("/").headers


def test_the_token_is_kept_nowhere(world):
    link = share(world.member, world.result, "download")
    client = visitor(world, *link)
    client.get(f"shared/{link[0]}")
    client.get(f"shared/{link[0]}/files/merged.mtz")
    db = world.hub.store.db
    for name in db.list_collection_names():
        for doc in db[name].find():
            assert link[1] not in str(doc), name


def test_making_ending_and_each_use_are_recorded(world):
    link = share(world.member, world.result, "download")
    client = visitor(world, *link)
    client.get(f"shared/{link[0]}")
    client.get(f"shared/{link[0]}")
    client.get(f"shared/{link[0]}/files/merged.mtz")
    end = f"results/{world.result}/shares/{link[0]}/end"
    world.member.post(end)
    world.member.post(end)  # again changes nothing
    client.get(f"shared/{link[0]}")
    dataset = world.hub.result_context(world.result)["dataset"].id
    events = [e for e in world.hub.events_after(dataset_id=dataset) if "share" in e["kind"]]
    assert [e["kind"] for e in events] == [
        "share.made",
        "share.opened",
        "share.opened",
        "share.downloaded",
        "share.ended",
    ]
    assert events[0]["by"] == {"kind": "person", "id": world.ada}
    assert events[3]["file"] == "merged.mtz" and events[3]["result_id"] == world.result
    row = world.member.get(f"results/{world.result}/shares").json()[0]
    assert (row["opened"], row["downloaded"]) == (2, 1) and row["last_used"]


def test_a_superseded_result_says_so_and_leads_nowhere(world):
    link = share(world.member, world.result)
    corrected = world.make_result(1, supersedes=world.result)
    got = visitor(world, *link).get(f"shared/{link[0]}")
    assert got.json()["superseded"] is True
    assert corrected not in got.text


def test_guessing_is_slowed_and_a_right_link_still_opens(world):
    link = share(world.member, world.result)
    client = visitor(world)
    codes = [
        client.post(f"shared/{link[0]}/open", json={"token": f"guess-{n}"}).status_code
        for n in range(25)
    ]
    assert codes[:20] == [404] * 20 and codes[20:] == [429] * 5
    assert client.post(f"shared/{link[0]}/open", json={"token": link[1]}).status_code == 204
    big = client.post(f"shared/{link[0]}/open", json={"token": "x" * 5000})
    assert big.status_code == 413


def test_a_limit_counts_within_its_time():
    now = [0.0]
    limit = Limit(2, 60, clock=lambda: now[0])
    assert [limit.over("a") for _ in range(3)] == [False, False, True]
    assert limit.over("b") is False
    now[0] = 61
    assert limit.over("a") is False
