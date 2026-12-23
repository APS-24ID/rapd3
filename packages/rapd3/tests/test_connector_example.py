"""The example connector (`examples/folder_connector.py`): tried out by `rapd3 connector
check`, and beside a real hub."""

import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from rapd3.hub import connector_check
from rapd3.hub.api import make_app
from rapd3.hub.hub import Hub
from rapd3.hub.store import open_store
from rapd3.ids import new_id

EXAMPLE = Path(__file__).parents[1] / "examples" / "folder_connector.py"


@pytest.fixture
def example():
    spec = importlib.util.spec_from_file_location("folder_connector", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def folder(tmp_path):
    """A home with a group, a person in it, and a project."""
    group, user, project = new_id(), new_id(), new_id()
    for kind, source_id, values in (
        ("group", group, {"group_name": "Mine"}),
        ("user", user, {"user_name": "Ada", "email": "ada@example.org", "status": "ACTIVE"}),
        ("membership", f"{group}:{user}", {"group_id": group, "user_id": user}),
        ("project", project, {"group_id": group, "project_name": "lyso"}),
    ):
        file = tmp_path / "home" / kind / f"{source_id}.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(values))
    return tmp_path / "home"


@pytest.fixture
def serve():
    running = []

    def start(app) -> str:
        config = uvicorn.Config(app, port=0, log_level="error", timeout_graceful_shutdown=1)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        running.append((server, thread))
        while not server.started:
            time.sleep(0.02)
        return f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"

    yield start
    for server, thread in running:
        server.should_exit = True
        thread.join(5)


def try_out(example, home, serve, patience=20):
    """What the check says of a connector to this home."""
    stand = connector_check.StandIn()
    address = serve(connector_check.make_stand_in(stand, "t"))
    stop = threading.Event()
    connector = example.FolderConnector(home, example.Hub(address, "t"))
    thread = threading.Thread(target=connector.run, args=(stop.is_set, 0.2), daemon=True)
    thread.start()
    said = []
    try:
        connector_check.Trial(stand, patience, lambda ok, what: said.append((ok, what))).run()
    finally:
        stop.set()
        thread.join(10)
    return said, stand.faults


def test_the_example_passes_the_check(example, folder, serve):
    said, faults = try_out(example, example.Home(folder), serve)
    assert faults == [] and [what for ok, what in said if not ok] == []
    assert [what for _, what in said if "retired" in what] == ["retired the sample"]


def test_the_check_finds_what_is_wrong(example, folder, serve):
    class Careless(example.Home):
        def carry_out(self, change):
            if change["action"] == "make":  # an id of its own at each asking
                change = change | {"source_id": new_id()}
            if change["action"] == "change":  # and what is not given is lost
                return change["source_id"], {"group_id": new_id()} | change["values"]
            return super().carry_out(change)

        def _check(self, *_):
            pass

    said, _ = try_out(example, Careless(folder), serve)
    wrong = [what for ok, what in said if ok is False]
    assert "asked again, as after a lost answer, it made no second project" in wrong
    assert "left the rest of the project as it was" in wrong
    assert "refused to change a project that is not there" in wrong


def test_the_example_beside_a_hub(example, folder, serve):
    store = open_store()
    hub = Hub(store)
    token = hub.connectors.add("folder")
    connector = example.FolderConnector(
        example.Home(folder), example.Hub(serve(make_app(hub, site=None)), token)
    )
    connector.start()
    by = {"kind": "person", "id": "test"}
    (group,) = hub.records.find("group")
    (project,) = hub.records.find("project")
    assert group.source == "folder" and hub.members.of(group.id, None)[0]["user_name"] == "Ada"

    hub.records.edit("project", project.id, {"spacegroup": "P212121"}, by=by)
    hub.records.create("project", {"group_id": group.id, "project_name": "lyso"}, by=by)
    added = hub.members.add(
        group.id, email="bo@example.org", user_name="Bo", roles=["admin"], by=by
    )
    assert connector.carry_changes(0) == 4 and len(added) == 2
    assert hub.records.get("project", project.id).values["spacegroup"] == "P212121"
    file = folder / "project" / f"{project.id}.json"
    assert json.loads(file.read_text())["spacegroup"] == "P212121"
    (refused,) = hub.connectors.requests()
    assert refused.reason == "the group has another project named lyso"
    assert [m["user_name"] for m in hub.members.of(group.id, None)] == ["Bo", "Ada"]
    user = next(m["user_id"] for m in hub.members.of(group.id, None) if m["user_name"] == "Bo")
    hub.members.remove(group.id, user, by=by)
    connector.carry_changes(0)
    assert len(hub.members.of(group.id, None)) == 1
    hub.members.add(group.id, email="bo@example.org", roles=["member"], by=by)  # and back
    connector.carry_changes(0)
    assert [m["roles"] for m in hub.members.of(group.id, None)] == [["member"], ["member"]]

    file.write_text(json.dumps(json.loads(file.read_text()) | {"project_name": "renamed"}))
    connector.send_records()
    assert hub.records.get("project", project.id).values["project_name"] == "renamed"
    store.close()
