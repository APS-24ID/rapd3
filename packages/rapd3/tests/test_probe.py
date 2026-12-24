import os
import stat
from typing import ClassVar

from rapd3.worker.probe import capabilities, probe_programs, version_tuple, why_not


def _program(folder, name, version):
    path = folder / name
    path.write_text(f"#!/bin/sh\necho '{name} {version}'\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _wrapper(name, minimum=None):
    class W:
        program: ClassVar[str] = name

        @staticmethod
        def probe(path):
            import subprocess

            out = subprocess.run([path], capture_output=True, text=True).stdout.split()
            return out[1] if len(out) > 1 else None

    W.minimum = minimum
    return W


def _pipeline(name, *wrappers, needs_gpu=False):
    class P:
        pass

    P.name, P.wrappers, P.needs_gpu = name, wrappers, needs_gpu
    return P


def test_versions_compare_as_numbers():
    assert version_tuple("1.10.0") > version_tuple("1.9.9")
    assert version_tuple("1.3.5") == (1, 3, 5)
    assert version_tuple(None) is None and version_tuple("1.3-beta") is None


def test_programs_are_found_with_their_versions(tmp_path, monkeypatch):
    _program(tmp_path, "mxi", "1.3.5")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}/usr/bin:/bin")
    found = probe_programs([_pipeline("a", _wrapper("mxi"), _wrapper("dimple"))])
    assert found["mxi"]["version"] == "1.3.5" and found["mxi"]["path"] == str(tmp_path / "mxi")
    assert found["dimple"] == {"path": None, "version": None, "probed": found["dimple"]["probed"]}


def test_what_a_worker_can_run_and_why_not(tmp_path, monkeypatch):
    _program(tmp_path, "mxi", "1.2.0")
    _program(tmp_path, "refmac5", "5.9")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}/usr/bin:/bin")
    pipelines = {
        "old-mxi": _pipeline("old-mxi", _wrapper("mxi", "1.3.5")),
        "any-mxi": _pipeline("any-mxi", _wrapper("mxi")),
        "dimple": _pipeline("dimple", _wrapper("dimple"), _wrapper("refmac5")),
        "gpu-only": _pipeline("gpu-only", needs_gpu=True),
    }

    def find(name):
        if name == "broken":
            raise ImportError("no module named x")
        return pipelines[name]

    takes, cannot, programs = capabilities([*pipelines, "broken"], gpu=False, find=find)
    assert takes == ["any-mxi"]
    assert cannot == {
        "old-mxi": "mxi 1.2.0 is below 1.3.5",
        "dimple": "dimple not found",
        "gpu-only": "needs a GPU",
        "broken": "cannot be loaded: no module named x",
    }
    assert set(programs) == {"mxi", "dimple", "refmac5"}
    assert why_not(pipelines["gpu-only"], programs, gpu=True) is None


def test_a_program_that_cannot_be_used_here_says_why(tmp_path, monkeypatch):
    _program(tmp_path, "xds", "2026.4.16")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}/usr/bin:/bin")
    wrapper = _wrapper("xds")
    wrapper.problem = staticmethod(lambda path: "xds has no HDF5 plug-in")
    pipeline = _pipeline("integrate", wrapper)
    takes, cannot, programs = capabilities(["integrate"], gpu=False, find=lambda n: pipeline)
    assert takes == [] and cannot == {"integrate": "xds has no HDF5 plug-in"}
    assert programs["xds"]["problem"] == "xds has no HDF5 plug-in"
    wrapper.problem = staticmethod(lambda path: None)
    assert capabilities(["integrate"], gpu=False, find=lambda n: pipeline)[0] == ["integrate"]


def test_a_named_only_pipeline_is_taken_only_by_name():
    pipeline = _pipeline("long")
    pipeline.named_only = True
    assert capabilities(["long"], gpu=False, find=lambda n: pipeline)[0] == ["long"]
    takes, cannot, _ = capabilities(["long"], gpu=False, find=lambda n: pipeline, named=False)
    assert takes == [] and cannot == {"long": "taken only when named with --takes"}
