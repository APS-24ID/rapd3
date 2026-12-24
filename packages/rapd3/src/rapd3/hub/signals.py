"""What a `signal.dataset` must hold (signalling note, sections 3 and 4).

The hub acts on a signal (`Hub.receive_signal`) only if it passes `problem()`;
otherwise it records why in a `signal.refused` event and goes on.
"""

SIGNAL_TYPE = "signal.dataset"
STATES = ("anticipated", "withdrawn", "started", "progress", "complete", "aborted")
KINDS = ("run", "snapshot")
# What each state makes the dataset; the first two make no dataset.
DATASET_STATE = {
    "started": "collecting",
    "progress": "collecting",
    "complete": "complete",
    "aborted": "aborted",
}
# Kept in the dataset's meta, as the sender gave them.
KEPT = (
    "beamline",
    "sender_ref",
    "series_unique_id",  # the detector's unique id for the series, whatever `source_ids` holds
    "modified",
    "expected_frames",
    "frames_written",
    "run_number",
    "puck",
    "sample_position",
    "session_id",
    "sample_id",
    "mount_seq",  # the beamline's count of mounts: what was collected from one crystal
    "crystal",
    "group_name",
    "reason",
    "point",  # which point of a multipoint record a series is, from 0 (ADR 0017)
    "wedges",  # the rotation of each wedge, as collected (ADR 0018)
    "exposure",  # seconds an image
    "transmission",  # percent
)
ANTICIPATED_FOR_S = 30 * 60  # an anticipated dataset with no `started` expires (3.1)


def problem(body: dict) -> str | None:
    """Why the hub cannot act on this signal, or None."""
    state = body.get("state")
    if state not in STATES:
        return f"state {state!r} is not one of {', '.join(STATES)}"
    if not body.get("sender_ref") and not body.get("source_ids"):
        return "no sender_ref or source_ids to know the dataset by"
    if state == "withdrawn":
        return None
    if "wedges" in body and (wrong := wedges_problem(body["wedges"])):
        return wrong
    kind = body.get("kind")
    if kind not in KINDS:
        # Refused even when only anticipated, or it would expire as if withdrawn.
        return "no kind" if kind is None else f"kind {kind!r} is not one of {', '.join(KINDS)}"
    if state == "anticipated":
        return None
    files = body.get("files")
    if not body.get("storage") or not isinstance(files, list) or not files:
        return "no storage and files to find the data by"
    return None


def source_of(body: dict) -> tuple[str | None, str | None]:
    """The dataset's source and the source's own id for it: the beamline with its
    system's record id (`C:controls`, id), or none (section 4)."""
    ids = body.get("source_ids") or {}
    if not ids:
        return None, None
    system = sorted(ids)[0]
    beamline = body.get("beamline") or ""
    return f"{beamline}:{system}", str(ids[system])


def wedges_problem(wedges) -> str | None:
    """Why `wedges` is not a list of `{start, width, images}` in the file's order, or None.

    `start` and `width` are degrees of the scan axis's rotation, `images` how many
    consecutive images of the master file the wedge holds (ADR 0018)."""
    if not isinstance(wedges, list) or not wedges:
        return "wedges is not a list of wedges"
    for i, w in enumerate(wedges):
        if not isinstance(w, dict) or set(w) != {"start", "width", "images"}:
            return f"wedge {i} is not {{start, width, images}}"
        numbers = all(isinstance(w[k], (int, float)) and not isinstance(w[k], bool) for k in w)
        if not numbers or isinstance(w["images"], float) or w["images"] < 1 or w["width"] <= 0:
            return f"wedge {i} needs a start, a width above 0 and at least one image"
    return None
