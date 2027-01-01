"""Stand-ins for the programs of the compared integrations, by the name they are run as.

xds_par, pointless, aimless, ctruncate, freerflag, DIALS, xia2 and process (autoPROC) write what
the real ones do, small, in their own formats: the reports as XDS (2026), CCP4 9, xia2 3.21
and autoPROC 1.0.5 write them, the reflections made with gemmi for a tetragonal crystal
that never was. `FAKE_REDUCTION` is what goes wrong, as each program below says. What the
display blocks are read from is in `printed/`, trimmed from real runs; `bare` leaves it out.
"""

import json
import os
import re
import sys
from pathlib import Path

MODE = os.environ.get("FAKE_REDUCTION", "")
CELL = (58.0, 58.0, 150.0, 90.0, 90.0, 90.0)
SG = "P 41 21 2"
EDGE, REAL = 1.2, 1.5  # Å: what the detector reaches, and what the crystal does


def say(*lines):
    print(*lines, sep="\n")


def printed(name):
    """A sample of what the real program writes, for the display blocks."""
    path = Path(__file__).with_name("printed") / name
    return "" if MODE == "bare" else path.read_text()


def write_mtz(path, *, merged, free=None, d_min=6.0):
    import gemmi
    import numpy as np

    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = gemmi.SpaceGroup(SG)
    mtz.set_cell_for_all(gemmi.UnitCell(*CELL))
    mtz.add_dataset("fake")
    hkl = gemmi.make_miller_array(mtz.cell, mtz.spacegroup, d_min)
    strength = 1000 * np.exp(-hkl.sum(axis=1) / 20.0)
    if merged:
        columns = [("IMEAN", "J", strength), ("SIGIMEAN", "Q", strength / 20 + 1)]
        if free:
            columns.append((free, "I", np.arange(len(hkl)) % 20))
    else:
        hkl = np.repeat(hkl, 4, axis=0)
        n = np.arange(len(hkl))
        strength = np.repeat(strength, 4) * (1 + 0.02 * (n % 4))
        columns = [
            ("M/ISYM", "Y", 1 + n % 2),
            ("BATCH", "B", 1 + n % 5),
            ("I", "J", strength),
            ("SIGI", "Q", strength / 20 + 1),
        ]
        for number in range(1, 6):
            batch = gemmi.Mtz.Batch()
            batch.number = number
            mtz.batches.append(batch)
    for label, kind, _ in columns:
        mtz.add_column(label, kind)
    mtz.set_data(np.column_stack([hkl, *(c[2] for c in columns)]).astype(np.float32))
    mtz.write_to_file(str(path))


# XDS


def xds_par():
    """blank: no spots; few: 9 spots; lattice: nothing indexes; half: only the first half
    does; poor: too few spots fit, whatever the images; unreadable: no images; size: its own
    spot sizes fail; integrate, correct: that step fails; weak: nothing significant;
    second: the second pass fails."""
    say("", " ***** XDS ***** (VERSION Apr 16, 2026  BUILT=20260616)  24-Dec-2026", "")
    if MODE == "expired":
        say(" Sorry, the licence for this version has expired")
        return
    if not Path("XDS.INP").is_file():
        say(" !!! ERROR !!! CANNOT OPEN OR READ XDS.INP")
        return
    text = Path("XDS.INP").read_text()
    given = dict(re.findall(r"^([^=\n]+)= *(.*)$", text, re.M))
    count = Path("runs")
    passes = int(count.read_text()) if count.exists() else 0
    for step in given["JOB"].split():
        if step == "INTEGRATE":
            passes += 1
            count.write_text(str(passes))
        error = globals()[f"_{step.lower()}"](given, passes)
        if error:
            say("", f" !!! ERROR !!! {error}", "")
            return


def _xycorr(given, _):
    if MODE == "unreadable":
        return "CANNOT OPEN OR READ FILE ../images/x_000001.h5"
    image = Path(given["NAME_TEMPLATE_OF_DATA_FRAMES"].replace("??????", "master"))
    assert image.is_file(), "the images are not where XDS.INP says"
    assert Path(given["LIB"]).is_file()
    Path("XYCORR.LP").write_text(" XYCORR\n")


def _init(given, _):
    Path("INIT.LP").write_text(" INIT\n")
    Path("BKGINIT.cbf").write_text("a large file")


def _colspot(given, _):
    spots = {"blank": 0, "few": 9}.get(MODE, 1200)
    Path("COLSPOT.LP").write_text(
        f" NUMBER OF DIFFRACTION SPOTS SAVED (SPOT.XDS)       {spots:>10}\n"
    )
    if not spots:
        return "NO STRONG SPOTS FOUND"
    Path("SPOT.XDS").write_text("spots")


def _idxref(given, _):
    a, b = map(int, given["SPOT_RANGE"].split())
    whole = given["DATA_RANGE"].split() == [str(a), str(b)]
    if MODE == "lattice" or (MODE == "half" and whole):
        Path("IDXREF.LP").write_text(" IDXREF\n")
        return "CANNOT INDEX REFLECTIONS"
    fit = 300 if MODE == "poor" else 1100
    cells = "      58.0   58.0  150.0  90.0  90.0  90.0"
    Path("IDXREF.LP").write_text(
        f"       {fit} OUT OF       1200 SPOTS INDEXED.\n"
        f" *  44        aP          0.0{cells}\n *  35        mP          0.6{cells}\n"
        f" *  21        tP          1.8{cells}\n    3        cP        980.5{cells}\n"
    )
    Path("XPARM.XDS").write_text(f"indexed with {a} to {b}")
    if MODE == "poor":
        return "INSUFFICIENT PERCENTAGE (< 50%) OF INDEXED REFLECTIONS"


def _defpix(given, _):
    Path("DEFPIX.LP").write_text(" DEFPIX\n")


def _integrate(given, passes):
    Path("INTEGRATE.LP").write_text(
        f" INTEGRATE from {Path('XPARM.XDS').read_text()}\n" + printed("INTEGRATE.LP")
    )
    if MODE == "size" and "REFLECTING_RANGE" not in given:
        return "DETERMINATION OF SPOT SIZE PARAMETERS HAS FAILED"
    if MODE == "integrate" or (MODE == "second" and passes > 1):
        return "AUTOMATIC DETERMINATION OF PROFILES HAS FAILED"
    Path("INTEGRATE.HKL").write_text("a large file")


def _correct(given, passes):
    if MODE == "correct":
        Path("CORRECT.LP").write_text(" CORRECT\n")
        return "INSUFFICIENT NUMBER OF ACCEPTED REFLECTIONS"
    high = float(given["INCLUDE_RESOLUTION_RANGE"].split()[1]) or EDGE
    rows = []
    for d in [x for x in (6.0, 4.0, 3.0, 2.4, 2.0, 1.8, 1.6, REAL, 1.4, 1.3, EDGE) if x >= high]:
        good = d >= REAL and MODE != "weak"
        rows.append(
            f"{d:>10.2f}       10000    1000        1000       99.9%       4.0%      4.1%"
            f"    10000   {12.0 if good else 0.4:.2f}     4.2%    {'99.1*' if good else '2.0 '}"
            "     2    0.80     500"
        )
    Path("CORRECT.LP").write_text(
        " SUBSET OF INTENSITY DATA WITH SIGNAL/NOISE >= -3.0 AS FUNCTION OF RESOLUTION\n"
        + "\n".join(rows)
        + "\n     total       99999    9999        9999       99.9%       4.0%      4.1%"
        "    99999   10.00     4.2%    99.9*     2    0.80     500\n"
    )
    Path("GXPARM.XDS").write_text("refined geometry")
    Path("XDS_ASCII.HKL").write_text(
        "!FORMAT=XDS_ASCII    MERGE=FALSE    FRIEDEL'S_LAW=FALSE\n"
        f"!INCLUDE_RESOLUTION_RANGE=   200.000     {rows and high:.3f}\n"
        "!SPACE_GROUP_NUMBER=   89\n"
        "!UNIT_CELL_CONSTANTS=    58.010    58.010   150.020  90.000  90.000  90.000\n"
        "!REFLECTING_RANGE_E.S.D.=     0.065\n!X-RAY_WAVELENGTH=  0.979050\n"
        "!INCIDENT_BEAM_DIRECTION=  0.002000 -0.008000  0.999960\n"
        "!NX=  4  NY=  4    QX=  0.075000  QY=  0.075000\n!ORGX=   2.60  ORGY=   2.90\n"
        "!DETECTOR_DISTANCE=   199.900\n!VARIANCE_MODEL=  1.000E+00  2.500E-03\n"
        f"!END_OF_HEADER\n{high}\n"
    )


# CCP4


def _arguments():
    args = sys.argv[1:]
    given = dict(zip(args[::2], args[1::2], strict=True))
    return given, sys.stdin.read() if args else ""


def _banner(name, version):
    say(f" ### CCP4 9.0: {name}    version {version} : 01/02/26 ###")


def pointless():
    """pointless: it fails."""
    _banner("POINTLESS", "1.15.2")
    given, keywords = _arguments()
    if not given:
        return 1
    if MODE == "pointless":
        say(" FATAL ERROR message:", "  No reflections in the file")
        return 1
    chosen = re.search(r'SPACEGROUP "(.+)"', keywords)
    high = Path(given["xdsin"]).read_text().split()[-1]
    Path(given["hklout"]).write_text(high)
    Path(given["xmlout"]).write_text(
        "<POINTLESS>"
        + re.sub("</?POINTLESS>", "", printed("pointless.xml"))
        + "<LaueGroupScoreList><LaueGroupScore Accept='Accepted'><LaueGroupName>"
        "P 4/m m m</LaueGroupName></LaueGroupScore></LaueGroupScoreList><SpacegroupList>"
        f"<Spacegroup><SpacegroupName>{SG}</SpacegroupName><TotalProb>0.96</TotalProb>"
        "</Spacegroup><Spacegroup><SpacegroupName>P 43 21 2</SpacegroupName>"
        "<TotalProb>0.96</TotalProb></Spacegroup><Spacegroup><SpacegroupName>P 4 21 2"
        "</SpacegroupName><TotalProb>0.01</TotalProb></Spacegroup></SpacegroupList>"
        f"<BestSolution><GroupName>{chosen[1] if chosen else SG}</GroupName><ReindexOperator>"
        "[h,k,l]</ReindexOperator><LGProb>0.99</LGProb><TotalProb>0.96</TotalProb>"
        "</BestSolution></POINTLESS>"
    )


AIMLESS = {
    "ResolutionLow": (58.0, 58.0, "{outer}"),
    "ResolutionHigh": ("{high}", 6.0, "{high}"),
    "NumberObservations": (90000, 1500, 9000),
    "NumberReflections": (9000, 150, 900),
    "Completeness": (99.9, 99.8, 98.7),
    "Multiplicity": (10.0, 10.0, 10.0),
    "MeanIoverSD": (15.0, 50.0, "{strength}"),
    "RmergeOverall": (0.08, 0.03, 0.9),
    "RmeasOverall": (0.084, 0.032, 0.95),
    "RpimOverall": (0.027, 0.01, 0.3),
    "CChalf": (0.999, "{inner}", 0.6),
    "AnomalousCompleteness": (99.0, 98.0, 97.0),
    "AnomalousMultiplicity": (5.1, 5.6, 5.0),
    "AnomalousCChalf": (0.1, 0.3, 0.01),
}


def aimless():
    """noise: no signal even at low resolution; soft: I/σ(I) falls to its limit at 1.8 Å."""
    _banner("AIMLESS", "0.8.3")
    given, keywords = _arguments()
    if not given:
        return 1
    assert "ANOMALOUS ON" in keywords and "SCALES CONSTANT" in keywords
    cut = re.search(r"RESOLUTION HIGH ([\d.]+)", keywords)
    high = float(cut[1]) if cut else float(Path(given["hklin"]).read_text())
    fill = {
        "high": high,
        "outer": high + 0.03,
        "inner": 0.05 if MODE == "noise" else 0.998,
        "strength": 2.0,
    }
    figures = "".join(
        f"<{tag}><Overall>{str(v[0]).format(**fill)}</Overall><Inner>"
        f"{str(v[1]).format(**fill)}</Inner><Outer>{str(v[2]).format(**fill)}</Outer></{tag}>"
        for tag, v in AIMLESS.items()
    )
    step = 1 / high**2 / 5
    middles = [(n + 0.5) * step for n in range(5)]

    def table(name, headers, rows):
        body = "\n".join(" ".join(map(str, r)) for r in rows)
        return f"<CCP4Table id='{name}'><headers>{headers}</headers><data>{body}</data></CCP4Table>"

    tables = (
        table(
            "Graph-CompletenessVsResolution",
            "N 1/d^2 Dmid Nmeas Nref %poss Mlplct AnoCmp AnoMlt",
            [(n + 1, m, 0, 18000, 1800, 99.9, 10, 99, 5) for n, m in enumerate(middles)],
        )
        + table(
            "Graph-CChalf",
            "N 1/d^2 Dmid CCanom CC1/2",
            [(n + 1, m, 0, 0.1, 0.999 - 0.08 * n) for n, m in enumerate(middles)],
        )
        + table(
            "Graph-StatsAllVsResolution",
            "N 1/d^2 Dmid RmrgOv RmeasOv RpimOv",
            [(n + 1, m, 0, 0.03 * 2**n, 0.032 * 2**n, 0.01 * 2**n) for n, m in enumerate(middles)],
        )
        + table(
            "Graph-StatsVsResolution",
            "N 1/d^2 Dmid Mn(I/sd)",
            [(n + 1, m, 0, 50 / 2**n) for n, m in enumerate(middles)],
        )
    )
    soft = 1.8 if MODE == "soft" else high
    limits = "".join(
        f"<ResolutionLimitEstimate type='{kind}'><Direction>Overall</Direction><Threshold>"
        f"{threshold}</Threshold><MaximumResolution>{d}</MaximumResolution>"
        "</ResolutionLimitEstimate>"
        for kind, threshold, d in (("CChalf", 0.3, high), ("I/sd", 1.5, soft))
    )
    batches = re.sub("</?AIMLESS>", "", printed("aimless.xml"))
    names = ("a", "b", "c", "alpha", "beta", "gamma")
    cell = "".join(f"<{k}>{v}</{k}>" for k, v in zip(names, CELL, strict=True))
    Path(given["xmlout"]).write_text(
        f"<AIMLESS>{tables}{batches}<Result><Dataset name='x'><SpacegroupName>{SG}</SpacegroupName>"
        f"<cell>{cell}</cell>{figures}<AnomalousNPslope>1.02</AnomalousNPslope>{limits}"
        "</Dataset></Result></AIMLESS>"
    )
    out = Path(given["hklout"])
    write_mtz(out, merged=True)
    write_mtz(out.with_name(f"{out.stem}_unmerged.mtz"), merged=False)


def ctruncate():
    say("CCP4 ctruncate version 1.17.29 : 01/02/26")
    args = sys.argv[1:]
    if not args:
        return 1
    given = dict(zip(args[::2], args[1::2], strict=True))
    assert Path(given["-hklin"]).is_file()
    write_mtz(given["-hklout"], merged=True)
    say(" Estimate of Wilson B factor:  21.500 A**2", printed("ctruncate.log"))


def freerflag():
    _banner("FREERFLAG", "2.2")
    given, keywords = _arguments()
    if not given:
        return 1
    assert "FREERFRAC 0.05" in keywords
    write_mtz(given["hklout"], merged=True, free="FreeR_flag")


# DIALS and xia2


def merging_table(high, inner):
    return {
        "Low resolution limit": [58.0, 58.0, high + 0.03],
        "High resolution limit": [high, 3.94, high],
        "Total observations": [91000, 4500, 4400],
        "Total unique": [9100, 450, 440],
        "Completeness": [100.0, 100.0, 99.0],
        "Multiplicity": [10.0, 10.0, 10.0],
        "I/sigma": [14.0, 48.0, 1.1],
        "Rmerge(I)": [0.09, 0.035, 1.3],
        "Rmeas(I)": [0.095, 0.037, 1.37],
        "Rpim(I)": [0.03, 0.012, 0.43],
        "CC half": [0.999, inner, 0.34],
        "Anomalous completeness": [99.9, 99.9, 98.0],
        "Anomalous multiplicity": [5.2, 5.8, 5.1],
        "Anomalous correlation": [0.05, 0.2, 0.0],
        "Anomalous slope": [1.0],
    }


def merging_statistics(high):
    n = 5
    step = 1 / high**2 / n
    shells = {
        "d_star_sq_max": [i * step for i in range(n)],
        "d_star_sq_min": [(i + 1) * step for i in range(n)],
        "n_obs": [18000] * n,
        "n_uniq": [1800] * n,
        "completeness": [100.0] * n,
        "multiplicity": [10.0] * n,
        "i_over_sigma_mean": [45 / 2**i for i in range(n)],
        "r_merge": [0.035 * 2**i for i in range(n)],
        "r_meas": [0.037 * 2**i for i in range(n)],
        "r_pim": [0.012 * 2**i for i in range(n)],
        "cc_one_half": [0.999 - 0.15 * i for i in range(n)],
        "cc_anom": [0.0] * n,
        "anom_completeness": [0.99] * n,
    }
    shells["overall"] = {k: v[0] for k, v in shells.items()}
    return shells


# DIALS

EXPERIMENT = {
    "beam": [{"direction": [0.0, 0.0, 1.0], "wavelength": 0.979}],
    "detector": [
        {
            "panels": [
                {
                    "fast_axis": [1.0, 0.0, 0.0],
                    "slow_axis": [0.0, -1.0, 0.0],
                    "origin": [-150.0, 160.0, -200.0],
                }
            ]
        }
    ],
}


def dials(step):
    """blank: no spots; lattice: nothing indexes; far: the model does not fit; integrate:
    no profiles; noise: no signal; edge: CC½ never falls; missing: no images; crash: a
    step dies of itself."""
    given = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a)
    for name in (a for a in sys.argv[1:] if "=" not in a and step != "import"):
        assert Path(name).is_file(), f"{step} was given {name}, which nothing wrote"
    high = float(given.get("d_min", 1.2))
    expt = json.dumps(EXPERIMENT)
    stops = {
        ("missing", "import"): "Sorry: No images could be read",
        ("lattice", "index"): "No suitable lattice could be found.",
        ("integrate", "symmetry"): (
            "Unable to process data due to absence of profile fitted reflections"
        ),
        ("crash", "scale"): "Sorry: std::bad_alloc",
    }
    if (MODE, step) in stops:
        say("DIALS 3.21", stops[MODE, step])
        return 1
    if step == "import":
        assert given["image_range"] == "1,5"
        Path("imported.expt").write_text(expt)
    elif step == "find_spots":
        spots = 0 if MODE == "blank" else 1200
        say(printed("dials.find_spots.log"), f"Saved {spots} reflections to strong.refl")
        Path("strong.refl").touch()
    elif step == "index":
        say("|          0 |        1140 |            60 |        95.0 |")
        Path("indexed.expt").write_text(expt)
        Path("indexed.refl").touch()
    elif step == "refine":
        off = 2.5 if MODE == "far" else 0.21
        say(
            "|   Exp |   Nref |   RMSD_X |   RMSD_Y |     RMSD_Z |",
            "|    id |        |     (px) |     (px) |   (images) |",
            "|-------+--------+----------+----------+------------|",
            f"|     0 |   1100 |  {off:.5f} |  0.17645 |    0.18132 |",
        )
        Path("refined.expt").write_text(expt)
        Path("refined.refl").touch()
    elif step == "integrate":
        say(printed("dials.integrate.log"))
        profile = {"profile": [{"sigma_m": 0.09}]}
        Path("integrated.expt").write_text(json.dumps(EXPERIMENT | profile))
        Path("integrated.refl").touch()
    elif step == "symmetry":
        say("Using space group P 41 21 2, space group P 43 21 2 is equally likely.")
        best = {"patterson_group": "-P 4 2", "likelihood": 0.97}
        scores = json.loads(printed("dials.symmetry.json") or "{}")
        scores["subgroup_scores"] = [best | {"cb_op": "a,b,c"}]
        Path("dials.symmetry.json").write_text(json.dumps(scores))
        Path("symmetrized.expt").write_text(expt)
        Path("symmetrized.refl").touch()
    elif step == "scale":
        model = {"configuration_parameters": {"error_model_parameters": [1.25, 0.04]}}
        Path("scaled.expt").write_text(json.dumps(EXPERIMENT | {"scaling_model": [model]}))
        Path("scaled.refl").touch()
    elif step == "estimate_resolution":
        say(f"Resolution cc_half:       {1.2 if MODE == 'edge' else 1.45}")
        lines = [{"x": [1 / 1.2**2, 0.01], "y": [0.1, 1.0]}]
        Path(given["output.json"]).write_text(json.dumps({"cc_half": {"data": lines}}))
    elif step == "merge":
        say(printed("dials.merge.log"))
        table = merging_table(high, 0.05 if MODE == "noise" else 0.999)
        table["Wilson B factor"] = [16.4]
        rows = ["                         Overall    Low     High"]
        rows += [f"{k:<24}" + "".join(f"  {v}" for v in row) for k, row in table.items()]
        both = {
            "table_1_stats": "\n".join(rows),
            "merging_stats": merging_statistics(high) | {"anom_completeness": [None] * 5},
            "merging_stats_anom": merging_statistics(high),
        }
        Path(given["output.json"]).write_text(json.dumps({"0.979": both}))
        write_mtz("merged.mtz", merged=True, free="FreeR_flag")
    elif step == "export":
        write_mtz(given["mtz.hklout"], merged=False)


def _dials_version():
    say("DIALS 3.21")


DIALS_STEPS = "import find_spots index refine integrate symmetry scale estimate_resolution"
for _step in f"{DIALS_STEPS} merge export".split():
    globals()[f"dials.{_step}"] = lambda step=_step: dials(step)
globals()["dials.version"] = _dials_version


# xia2


def xia2():
    """blank: no spots; lattice: nothing indexes; missing: no images; noise: no signal."""
    if "-version" in sys.argv:
        say("XIA2 3.21.1", "DIALS 3.21")
        return
    given = dict(a.split("=", 1) for a in sys.argv[1:])
    log = "XIA2 3.21.1\nDIALS 3.21\n-------------------- Spotfinding SWEEP1 --------------------\n"
    log += "------------------- Autoindexing SWEEP1 --------------------\n"
    error = {
        "blank": "Error: No spots found in sweep SWEEP1",
        "lattice": "Error: No suitable indexing solution found",
        "missing": "Error: Unable to open the images",
    }.get(MODE)
    if error:
        Path("xia2.txt").write_text(f"{log}{error}\n")
        say(error)
        return 1
    for folder in ("DataFiles", "LogFiles", "DEFAULT/NATIVE/SWEEP1/index"):
        Path(folder).mkdir(parents=True)
    index = (
        "|   Imageset |   # indexed |   # unindexed |   % indexed |\n"
        "|          0 |        1140 |            60 |        95.0 |\n"
    )
    Path("DEFAULT/NATIVE/SWEEP1/index/12_dials.index.log").write_text(index)
    Path("LogFiles/A_INDEX.log").write_text(index)
    log += "-------------------- Integrating SWEEP1 --------------------\n"
    log += "--------------------- Scaling DEFAULT ----------------------\n"
    Path("xia2.txt").write_text(log)
    high = float(given.get("xia2.settings.resolution.d_min", 1.45))
    inner = 0.05 if MODE == "noise" else 0.999
    table = merging_table(high, inner)
    scaler = {
        "_scalr_statistics": {'["A", "D", "N"]': table},
        "_scalr_resolution_limits": {"x": [high, None]},
        "_scalr_integraters": {"x": {"_intgr_reso_high": 1.2}},
        "_scalr_cell": list(CELL),
        "_scalr_cell_esd": [0.001, 0.001, 0.002, 0.0, 0.0, 1e-20],
        "_scalr_likely_spacegroups": [SG, "P 43 21 2"],
    }
    Path("xia2.json").write_text(json.dumps({"_crystals": {"DEFAULT": {"_scaler": scaler}}}))
    shells = merging_statistics(high)
    Path("LogFiles/A_merging-statistics.json").write_text(json.dumps(shells))
    Path("LogFiles/A_SCALE.log").write_text("scaled\n")
    Path("LogFiles/A_INTEGRATE.log").write_text(printed("dials.integrate.log"))
    Path("LogFiles/Xtriage.log").write_text(printed("Xtriage.log"))
    model = {"error_model_parameters": [1.1, 0.02]}
    Path("DataFiles/A_scaled.expt").write_text(
        json.dumps({"scaling_model": [{"configuration_parameters": model}]})
    )
    write_mtz("DataFiles/A_free.mtz", merged=True, free="FreeR_flag")
    write_mtz("DataFiles/A_scaled_unmerged.mtz", merged=False)


# autoPROC

STATISTICS = """<AutoProcScalingStatistics><scalingStatisticsType>{kind}</scalingStatisticsType>
<resolutionLimitLow>{low}</resolutionLimitLow><resolutionLimitHigh>{high}</resolutionLimitHigh>
<rMerge>0.08</rMerge><rMeasAllIPlusIMinus>{rmeas}</rMeasAllIPlusIMinus>
<rPimAllIPlusIMinus>0.02</rPimAllIPlusIMinus><nTotalObservations>90000</nTotalObservations>
<nTotalUniqueObservations>9000</nTotalUniqueObservations><meanIOverSigI>14.1</meanIOverSigI>
<completeness>{complete}</completeness><multiplicity>10.0</multiplicity><ccHalf>{cc}</ccHalf>
<anomalousCompleteness>97.1</anomalousCompleteness><anomalousMultiplicity>5.0
</anomalousMultiplicity><ccAnomalous>0.1</ccAnomalous></AutoProcScalingStatistics>"""


def _ispyb(high, inner, complete):
    shells = "".join(
        STATISTICS.format(kind=kind, low=low, high=d, rmeas=r, cc=cc, complete=complete)
        for kind, low, d, r, cc in (
            ("overall", 58.0, high, 0.085, 0.999),
            ("innerShell", 58.0, 5.0, 0.03, inner),
            ("outerShell", high + 0.05, high, 0.9, 0.5),
        )
    )
    names = ("a", "b", "c", "alpha", "beta", "gamma")
    cell = "".join(
        f"<refinedCell_{k}>{v}</refinedCell_{k}>" for k, v in zip(names, CELL, strict=True)
    )
    return (
        f"<?xml version='1.0'?><AutoProcContainer><AutoProc><spaceGroup>{SG}</spaceGroup>{cell}"
        f"</AutoProc><AutoProcScalingContainer><AutoProcScaling/>{shells}"
        "</AutoProcScalingContainer></AutoProcContainer>"
    )


STATS = """
        Resolution      #uniq     #Rfac  Rmerge   Rmeas    Rpim   #Isig  I/sigI     all     ano
-----------------------------------------------------------------------------------------------
    58.000 -   3.000    2269      4217   0.029   0.037   0.023    2269  25.670  0.9942  0.9199   \
2.15   1.52  0.9972     109 -0.0252   1.075   0.9942  0.9199
     3.000 -   1.300    2268      4162   0.032   0.041   0.026    2268   2.516  0.4096  0.2769   \
2.10   1.43  0.4964      93 -0.0657   0.933   0.8096  0.2769
-----------------------------------------------------------------------------------------------
Total:  58.000 -   1.300   45370     68580   0.362   0.507   0.355   45370   8.987  0.6066  \
0.2122   1.86   1.25  0.9917    1409  0.0252   0.819   0.9209  0.3077
"""


def process():
    """other: another program of the name; licence: no licence; blank: no spots; lattice:
    nothing indexes; broken: it stops for a reason of its own; noise: no signal; plain:
    STARANISO did not run."""
    if MODE == "other":
        say("process: a tool for something else", "Version: 3.2")
        return
    say("   Copyright (C) 2004-2023 by Global Phasing Limited", "")
    say("      Version:  1.0.5  <2024-01-23 02:46:51>", "")
    if MODE == "licence":
        say(" ERROR: no valid licence found for autoPROC")
        return 1
    if "-h" in sys.argv:
        return
    args = sys.argv[1:]
    folder = Path(args[args.index("-d") + 1])
    name, where, master, _first, _last = args[args.index("-Id") + 1].split(",")
    assert (Path(where) / master).is_file()
    folder.mkdir(parents=True)
    (folder / "args.txt").write_text("\n".join(args))
    out = folder / name
    out.mkdir(parents=True)
    spots = 0 if MODE == "blank" else 1200
    (out / "COLSPOT.LP").write_text(f" NUMBER OF DIFFRACTION SPOTS SAVED (SPOT.XDS) {spots}\n")
    if MODE == "blank":
        say(" ERROR: no spots")
        return 1
    if MODE == "lattice":
        (out / "IDXREF.LP").write_text(" !!! ERROR !!! CANNOT INDEX REFLECTIONS\n")
        say(" ERROR: indexing failed")
        return 1
    say(printed("autoproc.log"))
    (out / "IDXREF.LP").write_text("       1150 OUT OF       1200 SPOTS INDEXED.\n")
    (out / "XPARM.XDS").write_text("x")
    if MODE == "broken":
        say(" ERROR: a step could not write its file")
        return 1
    inner = 0.05 if MODE == "noise" else 0.999
    (folder / "autoPROC.xml").write_text(_ispyb(1.42, inner, 99.5))
    write_mtz(out / "truncate-unique.mtz", merged=True, free="FreeR_flag")
    write_mtz(out / "aimless_unmerged.mtz", merged=False)
    # As autoPROC has XDS write it, with both of the detector's axes turned round
    (out / "XDS_ASCII.HKL").write_text(
        "!FORMAT=XDS_ASCII    MERGE=FALSE    FRIEDEL'S_LAW=FALSE\n"
        "!INCIDENT_BEAM_DIRECTION= -0.003775  0.005168  0.999979\n"
        "!NX=  4148  NY=  4362    QX=  0.075000  QY=  0.075000\n"
        "!ORGX=   2080.58  ORGY=   2260.63\n!DETECTOR_DISTANCE=   270.263\n"
        "!DIRECTION_OF_DETECTOR_X-AXIS=  -1.00000   0.00000   0.00000\n"
        "!DIRECTION_OF_DETECTOR_Y-AXIS=   0.00000  -1.00000   0.00000\n"
        "!VARIANCE_MODEL=  3.027E+00  2.415E-02\n!END_OF_HEADER\n"
    )
    (folder / "report.pdf").write_bytes(b"%PDF-1.4 a report")
    (folder / "summary_inlined.html").write_text("<!DOCTYPE html><html><body>x</body></html>")
    if MODE != "plain":
        (folder / "autoPROC_staraniso.xml").write_text(_ispyb(1.30, inner, 60.7))
        write_mtz(out / "staraniso_alldata-unique.mtz", merged=True, free="FreeR_flag")
        (out / "staraniso_alldata-unique.stats").write_text(STATS)


if __name__ == "__main__":
    sys.exit(globals()[Path(sys.argv[0]).name]())
