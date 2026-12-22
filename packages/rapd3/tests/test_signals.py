"""Senders' signals: what the hub records for each state, in and out of order, and the
standard job a complete dataset starts (signalling note, sections 3.1 to 3.3 and 4)."""

import pytest

from rapd3.hub import Hub, open_store
from rapd3.hub.dispatch import Dispatcher
from rapd3.planner import start_planner

SENDER = "sender:X"


class Ticking:
    """The hub's clock, set by the test."""

    def __init__(self):
        self.now = "2026-12-14T12:00:00.000+00:00"

    def __call__(self):
        return self.now


def signal(state, ref="r1", **extra):
    body = {
        "state": state,
        "kind": "run",
        "storage": "beamline-data",
        "files": ["group/20261214/thaumatin_1_master.h5"],
        "sender_ref": ref,
        "beamline": "X",
        "source_ids": {"collector": ref},
    }
    return body | extra


@pytest.fixture
def hub(tmp_path, stubs):
    clock = Ticking()
    hub = Hub(open_store(), pipelines=lambda n: stubs[n], clock=clock)
    hub.clock_set = clock
    return hub


def kinds(hub):
    return [e["kind"] for e in hub.events_after()]


def test_a_collection_is_anticipated_collected_and_completed(hub):
    assert hub.receive_signal(signal("anticipated", expected_frames=1800), sender=SENDER)
    (early,) = hub.anticipations()
    assert early.expires == "2026-12-14T12:30:00.000+00:00" and early.kind == "run"
    hub.receive_signal(signal("started", expected_frames=1800), sender=SENDER)
    assert hub.anticipations() == []
    (dataset,) = hub.datasets()
    assert dataset.state == "collecting" and dataset.source == "X:collector"
    assert dataset.meta["anticipated_at"] == early.received
    hub.receive_signal(signal("progress", frames_written=600), sender=SENDER)
    hub.receive_signal(signal("progress", frames_written=300), sender=SENDER)  # stale
    hub.receive_signal(signal("complete", frames_written=1800, modified="t"), sender=SENDER)
    (dataset,) = hub.datasets()
    assert dataset.state == "complete" and dataset.meta["frames_written"] == 1800
    assert dataset.locations[0].storage == "beamline-data"
    assert kinds(hub) == [
        "dataset.anticipated",
        "dataset.collecting",
        "dataset.progress",
        "dataset.complete",
    ]
    assert hub.events_after()[-1]["via"] == "signal"


def test_a_repeated_or_late_signal_changes_nothing(hub):
    hub.receive_signal(signal("complete"), sender=SENDER)
    for late in ("complete", "started", "progress", "aborted", "anticipated"):
        assert hub.receive_signal(signal(late), sender=SENDER).startswith("dropped")
    assert len(hub.datasets()) == 1 and kinds(hub) == ["dataset.complete"]


def test_complete_after_aborted_corrects_it(hub):
    hub.receive_signal(signal("aborted", frames_written=10, reason="beam lost"), sender=SENDER)
    assert hub.datasets()[0].state == "aborted"
    hub.receive_signal(signal("complete", frames_written=1800), sender=SENDER)
    assert hub.datasets()[0].state == "complete"
    assert hub.events_after()[-1]["corrected"] is True


def test_a_dataset_is_found_by_its_place_when_the_sender_gives_no_id(hub):
    plain = signal("started")
    del plain["source_ids"]
    hub.receive_signal(plain, sender=SENDER)
    hub.receive_signal(signal("complete", ref="other") | {"source_ids": {}}, sender=SENDER)
    assert len(hub.datasets()) == 1 and hub.datasets()[0].state == "complete"


def test_an_anticipated_dataset_is_withdrawn_or_expires(hub):
    hub.receive_signal(signal("anticipated"), sender=SENDER)
    hub.receive_signal(signal("withdrawn", reason="sample lost") | {"kind": None}, sender=SENDER)
    assert hub.anticipations() == [] and hub.events_after()[-1]["reason"] == "sample lost"
    hub.receive_signal(signal("anticipated", ref="r2"), sender=SENDER)
    assert hub.expire_anticipations() == 0
    hub.clock_set.now = "2026-12-14T12:31:00.000+00:00"
    assert hub.expire_anticipations() == 1
    assert hub.events_after()[-1]["reason"].startswith("expired")
    assert hub.datasets() == []  # an anticipation is never a dataset


def test_a_signal_the_hub_cannot_act_on_is_refused_with_its_reason(hub):
    assert hub.receive_signal(signal("complete", kind=None), sender=SENDER) == "refused: no kind"
    hub.receive_signal(signal("complete", kind="raster"), sender=SENDER)
    hub.receive_signal(signal("complete", files=[]), sender=SENDER)
    hub.receive_signal(signal("finished"), sender=SENDER)
    hub.receive_signal(signal("anticipated", kind=None), sender=SENDER)
    reasons = [e["reason"] for e in hub.events_after()]
    assert reasons == [
        "no kind",
        "kind 'raster' is not one of run, snapshot",
        "no storage and files to find the data by",
        "state 'finished' is not one of anticipated, withdrawn, started, progress, "
        "complete, aborted",
        "no kind",
    ]
    assert hub.datasets() == [] and hub.anticipations() == []


def test_the_file_named_when_a_collection_completes_replaces_the_one_expected(hub):
    hub.receive_signal(signal("started"), sender=SENDER)
    hub.receive_signal(signal("complete", files=["group/real_name.nxs"]), sender=SENDER)
    (dataset,) = hub.datasets()
    assert [(loc.key, loc.original) for loc in dataset.locations] == [("group/real_name.nxs", True)]
    assert hub.events_after()[-1]["key"] == "group/real_name.nxs"
    # Not if another dataset holds that file.
    hub.receive_signal(signal("started", ref="r2", files=["group/b.nxs"]), sender=SENDER)
    named = signal("complete", ref="r2", files=["group/real_name.nxs"])
    hub.receive_signal(named, sender=SENDER)
    assert {d.locations[0].key for d in hub.datasets()} == {"group/real_name.nxs", "group/b.nxs"}


def test_a_dataset_keeps_the_detectors_series_id_beside_its_senders(hub):
    hub.receive_signal(signal("started", series_unique_id="01SERIES"), sender=SENDER)
    hub.receive_signal(signal("complete"), sender=SENDER)  # a later signal without it
    (dataset,) = hub.datasets()
    assert dataset.state == "complete" and dataset.meta["series_unique_id"] == "01SERIES"
    assert dataset.source_dataset_id != "01SERIES"
    assert {e["series_unique_id"] for e in hub.events_after() if e["dataset_id"]} == {"01SERIES"}


def test_a_snapshot_keeps_its_wedges_and_bad_wedges_are_refused(hub):
    wedges = [{"start": 290.0, "width": 1.0, "images": 1}, {"start": 380, "width": 1, "images": 1}]
    hub.receive_signal(
        signal("complete", kind="snapshot", wedges=wedges, exposure=0.05, transmission=25.0),
        sender=SENDER,
    )
    (dataset,) = hub.datasets()
    assert dataset.kind == "snapshot" and dataset.meta["wedges"] == wedges
    assert dataset.meta["exposure"] == 0.05 and dataset.meta["transmission"] == 25.0
    for bad, reason in [
        ([], "wedges is not a list of wedges"),
        ([{"start": 0, "width": 1}], "wedge 0 is not {start, width, images}"),
        ([{"start": 0, "width": 0, "images": 1}], "wedge 0 needs a start, a width above 0"),
        ([{"start": 0, "width": 1, "images": 1.5}], "wedge 0 needs"),
        ([{"start": "0", "width": 1, "images": 1}], "wedge 0 needs"),
    ]:
        assert hub.receive_signal(
            signal("complete", ref="r2", wedges=bad), sender=SENDER
        ).startswith(f"refused: {reason}")
    assert len(hub.datasets()) == 1


def test_a_complete_dataset_starts_its_standard_reduction_once(hub, nxmx):
    start_planner(hub, options={"reduce-when-complete": {"pipeline": "stub-reduce"}})
    hub.receive_signal(signal("started"), sender=SENDER)
    assert hub.jobs() == []  # nothing while collecting
    hub.receive_signal(signal("aborted"), sender=SENDER)
    assert hub.jobs() == []
    hub.receive_signal(signal("complete"), sender=SENDER)
    hub.receive_signal(signal("complete"), sender=SENDER)
    (job,) = hub.jobs()
    assert job.pipeline == "stub-reduce" and job.standard
    assert job.requester == {"kind": "rule", "id": "reduce-when-complete@1.0"}
    hub.add_dataset(storage="local", key=str(nxmx))  # as `rapd3 process` does
    assert len(hub.jobs()) == 1  # which queues its own


def test_the_dispatcher_acts_on_signals_and_again_on_those_read_before_a_restart(
    tmp_path, stubs, new_bus
):
    hub = Hub(open_store(), pipelines=lambda n: stubs[n])
    bus = new_bus()
    dispatcher = Dispatcher(hub, bus, storages={"results": tmp_path})
    bus.add("signals", "signal.dataset", signal("started"), sender=SENDER, msg_id="m1")
    dispatcher.tick()
    assert hub.datasets()[0].state == "collecting"
    bus.add("signals", "signal.dataset", signal("complete"), sender=SENDER, msg_id="m2")
    (read,) = bus.read("hub", "hub", ["signals"])  # then the hub stops before acting
    assert read.msg_id == "m2"
    Dispatcher(hub, bus, storages={"results": tmp_path}).tick()
    assert hub.datasets()[0].state == "complete"
    assert bus.pending("hub", "signals") == [] and bus.entries("signals") == []


def test_another_collection_at_a_dataset_s_path_is_refused_not_taken_for_it(hub):
    # A collection fails after it starts; a second, under a new record id, writes the
    # same files. The hub keeps one dataset for a path, so it refuses the second
    # rather than give the first record's dataset the second's data.
    hub.receive_signal(signal("started", ref="r1"), sender=SENDER)
    hub.receive_signal(signal("aborted", ref="r1"), sender=SENDER)
    said = hub.receive_signal(signal("started", ref="r2"), sender=SENDER)
    assert said.startswith("refused: beamline-data:group/20261214/thaumatin_1_master.h5")
    assert "collector r1" in said
    hub.receive_signal(signal("complete", ref="r2"), sender=SENDER)
    [dataset] = hub.datasets()
    assert (dataset.source_dataset_id, dataset.state) == ("r1", "aborted")
    refused = [e for e in hub.events_after() if e["kind"] == "signal.refused"]
    assert [e["state"] for e in refused] == ["started", "complete"]


def test_a_collection_does_not_take_another_record_s_anticipation_by_its_path(hub):
    hub.receive_signal(signal("anticipated", ref="r1"), sender=SENDER)
    hub.receive_signal(signal("withdrawn", ref="r1"), sender=SENDER)
    hub.receive_signal(signal("anticipated", ref="r2"), sender=SENDER)
    # r3, never anticipated, is collected at r2's planned path: r2's anticipation is
    # not r3's, and stays for r2.
    hub.receive_signal(signal("started", ref="r3"), sender=SENDER)
    [dataset] = hub.datasets()
    assert dataset.source_dataset_id == "r3"
    assert "anticipated_at" not in dataset.meta
    assert [a.source_dataset_id for a in hub.anticipations()] == ["r2"]


def test_a_dataset_known_only_by_its_path_is_still_found_by_it(hub):
    # A dataset added by path, with no source, is the one a signal for that path means.
    dataset, _ = hub.add_dataset(
        storage="beamline-data", key="group/20261214/thaumatin_1_master.h5"
    )
    assert f"dataset {dataset.id}" in hub.receive_signal(signal("complete"), sender=SENDER)
    assert len(hub.datasets()) == 1
