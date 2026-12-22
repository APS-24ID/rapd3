"""Write the static mockups of rapd3's website (rapd3-web-design.md, section 10).

Usage: python3 make_web_mockups.py
Writes web-mockups/*.html beside this script; open web-mockups/index.html.
Results use the public insulin test dataset's headline figures (zenodo 8376818);
the shells and everything else are made up to fit them.
"""
import math
from pathlib import Path

HTML = Path(__file__).parent / "web-mockups"

CSS = """
:root{--bg:#f5f6f8;--ink:#1b1f24;--mute:#56606b;--line:#d7dce2;--soft:#eceff3;--ok:#13704b;--run:#1d58b0;--warn:#9a4a00;--bad:#b42318;--q:#56606b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:#1d58b0;text-decoration:none}a:hover{color:#123d7d;text-decoration:underline}
.top{background:#14243b;color:#fff;display:flex;flex-wrap:wrap;align-items:center;gap:6px 18px;padding:8px 20px}.brand{font-weight:700;font-size:16px;color:#fff!important;letter-spacing:.2px}
.top nav{display:flex;gap:2px;flex-wrap:wrap}.top nav a{color:#d3dce6;padding:10px 10px;border-radius:6px;font-size:14px}.top nav a.on{background:#2b4366;color:#fff}.top nav a:hover{color:#fff;text-decoration:none}
.right{margin-left:auto;display:flex;gap:14px;align-items:center;color:#d3dce6;font-size:13px}.live{display:inline-flex;align-items:center;gap:6px}.dot{width:8px;height:8px;border-radius:50%;background:#45d19a;animation:pl 2s infinite}
@keyframes pl{50%{opacity:.35}}@media (prefers-reduced-motion:reduce){.dot{animation:none}}
main{max-width:1240px;margin:0 auto;padding:18px 20px 28px}.crumb{color:var(--mute);font-size:13px;margin-bottom:4px}h1{font-size:22px;margin:0 0 2px}h2{font-size:15px;margin:0 0 10px}h3{font-size:13px;margin:14px 0 6px;color:var(--mute);text-transform:uppercase;letter-spacing:.4px}.sub{color:var(--mute)}
.card{background:#fff;border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin-top:14px;min-width:0}.g2{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,460px),1fr));gap:0 16px}.hd{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:baseline;justify-content:space-between}
.chip{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;padding:1px 8px;border-radius:99px;border:1px solid currentColor;white-space:nowrap;background:#fff}.chip:before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.ok{color:var(--ok)}.run{color:var(--run)}.warn{color:var(--warn)}.bad{color:var(--bad)}.q{color:var(--q)}.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}
.tb{overflow-x:auto}table.t{width:100%;border-collapse:separate;border-spacing:0;overflow:clip;font-size:13px}.t th{text-align:left;font-weight:600;color:var(--mute);font-size:12px;border-bottom:1px solid var(--line);padding:6px 8px;white-space:nowrap}.t td{border-bottom:1px solid var(--soft);padding:7px 8px;vertical-align:top}.t tbody tr:last-child td{border-bottom:0}.t th.n{text-align:right}
.kf{display:flex;flex-wrap:wrap;gap:8px}.kf>div{background:#f0f4f9;border-radius:8px;padding:8px 12px;min-width:118px;flex:1 1 118px}.kf b{display:block;font-size:20px;font-variant-numeric:tabular-nums}.kf span{font-size:12px;color:var(--mute)}
.note{background:#fff6e0;border:1px solid #e9c66b;border-radius:8px;padding:9px 12px;margin-top:10px}.kv{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px;margin:0}.kv dt{color:var(--mute)}.kv dd{margin:0}
.steps{list-style:none;margin:0;padding:0}.steps li{display:flex;gap:10px;align-items:baseline;padding:6px 0;border-bottom:1px solid var(--soft)}.steps li:last-child{border-bottom:0}.steps .w{width:110px;flex:none}.steps .s{flex:1;color:var(--mute)}
.btn{display:inline-flex;align-items:center;min-height:36px;padding:6px 14px;border-radius:6px;border:1px solid var(--line);background:#fff;color:var(--ink);font:inherit;font-size:13px}.btn.p{background:#1d58b0;color:#fff;border-color:#1d58b0}
.part{border:1px dashed #9db6dc;background:#f5f9ff;border-radius:8px;padding:10px 12px;margin-top:10px}.foot{color:var(--mute);font-size:12px;margin-top:22px}
@media (max-width:640px){main{padding:12px 12px 24px}.hs{display:none}h1{font-size:19px}.who{display:none}.top{padding:6px 12px}.kf b{font-size:18px}.steps .w{width:92px}.card{padding:12px 10px}.t td,.t th{padding:6px 4px}.chip{font-size:11px;padding:1px 6px}.kf>div{min-width:100px;flex-basis:100px}}
.tg{width:28px;height:28px;margin:-4px 4px -4px -4px;border:0;background:none;color:var(--mute);font-size:13px;cursor:pointer;border-radius:4px}.tg:hover{background:var(--soft)}
.ses td:first-child{white-space:nowrap}.ses tr.open td{background:#f7f9fc;border-bottom-color:transparent}.ses tr.ex td{background:#f7f9fc;padding:2px 12px 14px 32px}.xw{display:grid;grid-template-columns:200px 1fr;gap:16px;align-items:start}.xw figure{margin:4px 0 0}.xw figcaption{font-size:12px;color:var(--mute);margin-top:4px}.xp+.xp{margin-top:6px}.xp h3{margin:4px 0 6px}.xp .t{background:#fff;border:1px solid var(--soft);border-radius:6px}.xp .kf>div{background:#fff;border:1px solid var(--soft);min-width:96px;flex-basis:96px}.xp .kf b{font-size:16px}
@media (max-width:640px){.tg{width:22px;margin-right:0}.ses tr.ex td{padding:2px 4px 12px}.xw{grid-template-columns:1fr}.xw figure{max-width:240px}}
"""

# --- page chrome ----------------------------------------------------------

NAV = [("status", "Status"), ("session", "My session"), ("pool", "Pool")]


def href(page, mode):
    return f"{page}.html" if mode == "html" else f"{page.capitalize()}.dc.html"


def chrome(mode, on, who, body):
    on_class = ' class="on"'
    nav = "".join(
        f'<a href="{href(p, mode)}"{on_class if p == on else ""}>{label}</a>'
        for p, label in NAV
    )
    over = href("index", mode) if mode == "html" else "Main.dc.html"
    return f"""<header class="top"><a class="brand" href="{href('status', mode)}">rapd3</a><nav>{nav}</nav>
<div class="right"><span class="live"><span class="dot"></span>live</span><span class="who">{who}</span></div></header>
<main>{body}<p class="foot">Mockup of <span class="mono">docs/research/rapd3-web-design.md</span> with sample values. <a href="{over}">All mockup pages</a></p></main>"""


def L(page, text, mode):
    return f'<a href="{href(page, mode)}">{text}</a>'


def chip(kind, text):
    return f'<span class="chip {kind}">{text}</span>'


def table(cols, rows, cls=""):
    """cols: list of (label, width%, opts) where opts may contain 'n' (numeric) and 'hs' (hide on phone)."""
    def c(opts):
        k = []
        if "n" in opts:
            k.append("n")
        if "hs" in opts:
            k.append("hs")
        return f' class="{" ".join(k)}"' if k else ""

    head = "".join(
        f'<th scope="col"{c(o)} style="width:{w}%">{lab}</th>' for lab, w, o in cols
    )
    body = ""
    for r in rows:
        cells = []
        for i, v in enumerate(r):
            v = "<br>" if v in ("", None) else v
            tag = "th" if i == 0 and "row" in cols[0][2] else "td"
            scope = ' scope="row"' if tag == "th" else ""
            cells.append(f"<{tag}{scope}{c(cols[i][2])}>{v}</{tag}>")
        body += "<tr>" + "".join(cells) + "</tr>"
    return f'<div class="tb"><table class="t {cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


# --- the insulin data -------------------------------------------------------
# Shells, low to high: d_low, d_high, completeness, multiplicity, I/sig, Rmeas, CC1/2
SHELLS = [
    (39.03, 2.71, 99.9, 21.6, 62.1, 0.041, 0.999),
    (2.71, 2.15, 100.0, 21.2, 44.8, 0.052, 0.999),
    (2.15, 1.88, 100.0, 21.0, 31.5, 0.068, 0.999),
    (1.88, 1.71, 100.0, 20.8, 20.6, 0.101, 0.998),
    (1.71, 1.59, 100.0, 20.6, 13.2, 0.162, 0.995),
    (1.59, 1.49, 100.0, 20.4, 8.1, 0.268, 0.986),
    (1.49, 1.42, 100.0, 20.1, 4.9, 0.452, 0.958),
    (1.42, 1.36, 100.0, 19.8, 2.9, 0.774, 0.890),
    (1.36, 1.31, 100.0, 19.4, 1.7, 1.320, 0.733),
    (1.31, 1.26, 99.8, 18.9, 1.0, 2.180, 0.384),
]


def plot_svg(key, ylabel, ymax, threshold=None, log=False, color="#1d58b0"):
    W, H, l, r, t, b = 440, 220, 46, 12, 14, 36
    pw, ph = W - l - r, H - t - b
    xmax = 1 / 1.26 ** 2

    def X(d):
        return l + pw * (1 / d ** 2) / xmax

    def Y(v):
        if log:
            v = max(v, 0.5)
            f = (math.log10(v) - math.log10(0.5)) / (math.log10(ymax) - math.log10(0.5))
        else:
            f = v / ymax
        return t + ph * (1 - f)

    idx = {"cc": 6, "isig": 4}[key]
    pts = []
    for s in SHELLS:
        mid = 1 / math.sqrt((1 / s[0] ** 2 + 1 / s[1] ** 2) / 2)
        pts.append((X(mid), Y(s[idx])))
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{color}"></circle>' for x, y in pts)
    grid = ""
    for d in (4.0, 2.5, 2.0, 1.6, 1.4, 1.26):
        x = X(d)
        grid += f'<line x1="{x:.1f}" y1="{t}" x2="{x:.1f}" y2="{t+ph}" stroke="#eceff3"></line>'
        grid += f'<text x="{x:.1f}" y="{t+ph+15}" text-anchor="middle" font-size="11" fill="#56606b">{d:g}</text>'
    yt = [0.5, 1, 2, 5, 10, 20, 50] if log else [0, 0.25, 0.5, 0.75, 1.0]
    for v in yt:
        if v > ymax:
            continue
        y = Y(v)
        grid += f'<line x1="{l}" y1="{y:.1f}" x2="{l+pw}" y2="{y:.1f}" stroke="#eceff3"></line>'
        grid += f'<text x="{l-6}" y="{y+4:.1f}" text-anchor="end" font-size="11" fill="#56606b">{v:g}</text>'
    thr = ""
    if threshold is not None:
        y = Y(threshold)
        thr = (
            f'<line x1="{l}" y1="{y:.1f}" x2="{l+pw}" y2="{y:.1f}" stroke="#9a4a00" stroke-dasharray="4 3"></line>'
            f'<text x="{l+6}" y="{y-5:.1f}" font-size="11" fill="#9a4a00">{threshold:g}: limit rule</text>'
        )
    return f"""<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="{ylabel} by resolution, falling from high to low resolution" style="max-width:{W}px;display:block">
{grid}<line x1="{l}" y1="{t+ph}" x2="{l+pw}" y2="{t+ph}" stroke="#9aa4ae"></line><line x1="{l}" y1="{t}" x2="{l}" y2="{t+ph}" stroke="#9aa4ae"></line>
{thr}<polyline points="{poly}" fill="none" stroke="{color}" stroke-width="2"></polyline>{dots}
<text x="{l+pw/2}" y="{H-3}" text-anchor="middle" font-size="11" fill="#56606b">Resolution (Å)</text>
<text x="12" y="{t+ph/2}" text-anchor="middle" font-size="11" fill="#56606b" transform="rotate(-90 12 {t+ph/2})">{ylabel}</text></svg>"""


# --- pages ---------------------------------------------------------------

def status(m):
    c_rows = [
        ["15", "ins_c5", chip("run", "collecting") + ' <span class="sub">1,912 / 3,600</span>', "", ""],
        [L("dataset", "14", m), "ins_c4", chip("run", "mxi: scaling") + " " + chip("q", "DIMPLE queued"), '<span class="sub">(I 2 3)</span>', ""],
        [L("reduce", "13", m), "ins_c3", chip("ok", "mxi") + " " + chip("ok", "DIMPLE"), "1.26", L("dimple", "0.202", m)],
        ["12", "ins_c2", chip("ok", "mxi") + " " + chip("ok", "DIMPLE"), "1.34", "0.211"],
        ["11", "ins_c1", chip("warn", "mxi: no diffraction"), "", ""],
    ]
    e_rows = [
        ["7", "kin_A07", chip("q", "expected"), "", ""],
        ["6", "kin_A06", chip("ok", "mxi") + " " + chip("run", "DIMPLE: refining"), "1.92", ""],
        ["5", "kin_A05", chip("ok", "mxi") + " " + chip("ok", "DIMPLE"), "1.88", "0.241"],
        ["4", "kin_A04", chip("ok", "mxi") + " " + chip("bad", "DIMPLE failed"), "2.05", ""],
    ]
    cols = [("Run", 10, ""), ("Sample", 18, ""), ("Processing", 42, ""), ("Res. Å", 14, "n"), ("R-free", 16, "n")]

    def bl(name, session, group, rows):
        return f"""<section class="card"><div class="hd"><h2>{name}</h2><span class="sub">{session}</span></div>
<p class="sub" style="margin:-4px 0 8px">{group}</p>{table(cols, rows)}</section>"""

    attn = table(
        [("What", 14, ""), ("Job", 18, ""), ("Dataset", 18, ""), ("Reason", 38, ""), ("When", 12, "n hs")],
        [
            [chip("bad", "failed"), "dimple-refine", "Beamline E, run 4", "Model cell is 6.2% from the data's (cell_mismatch)", "10:42"],
            [chip("warn", "lost"), "mxi-reduce", "Beamline E, run 2", "gpu-b stopped sending heartbeats; requeued, then succeeded on gpu-a", "09:15"],
            [chip("warn", "refused"), "signal", "Beamline C", "Snap pair has no kind rapd3 processes in phase 1", "08:57"],
        ],
    )
    body = f"""<p class="crumb">Staff</p><div class="hd"><h1>Beamline status</h1><span class="sub">Sunday 20 December · updated live</span></div>
<div class="kf" style="margin-top:12px"><div><b>2 / 4</b><span>workers busy · {L('pool','pool',m)}</span></div><div><b>1</b><span>job waiting: run 14's DIMPLE, for its mxi</span></div><div><b>1</b><span>failed in 24 h</span></div><div><b>1</b><span>lost in 24 h</span></div><div><b>2 s</b><span>outlet behind rapd3 · notice 18,204 sent; warns when silent or 5 min behind</span></div></div>
<div class="g2">{bl('Beamline C', 'day 2 of 3', 'Birchwood Lab · project insulin-cubic', c_rows)}{bl('Beamline E', 'day 1 of 2', 'Tarn Group · project kinase-fragments', e_rows)}</div>
<section class="card"><h2>Needs attention (last 24 h)</h2>{attn}</section>"""
    return chrome(m, "status", "staff · R. Okoye", body)


def snapshot(rot, w=1.0, crystal=True):
    """A drawn stand-in for the sample camera's picture: loop, crystal and the beam's crosshair."""
    xtal = ""
    if crystal:
        pts = " ".join(f"{100 + 26 * w * math.cos(math.radians(a + rot)):.1f},{78 + 20 * w * math.sin(math.radians(a + rot)):.1f}" for a in (0, 60, 120, 180, 240, 300))
        xtal = f'<polygon points="{pts}" fill="#bcd3ea" fill-opacity=".75" stroke="#e8f1fb" stroke-width="1.5"></polygon>'
    return f"""<svg viewBox="0 0 200 150" width="100%" role="img" aria-label="Placeholder for the sample camera picture at collection, with the beam position marked" style="display:block;border-radius:6px;background:#2a3340">
<rect width="200" height="150" fill="url(#bg{rot})"></rect><defs><radialGradient id="bg{rot}" cx=".5" cy=".5" r=".7"><stop offset="0" stop-color="#4a5868"></stop><stop offset="1" stop-color="#1f2731"></stop></radialGradient></defs>
<path d="M100 150 L100 118" stroke="#8a96a5" stroke-width="5"></path><ellipse cx="100" cy="80" rx="44" ry="38" fill="#9fb3c8" fill-opacity=".18" stroke="#c7d3df" stroke-width="2.5"></ellipse>{xtal}
<g stroke="#ff4d4d" stroke-width="1.5"><line x1="100" y1="62" x2="100" y2="94"></line><line x1="84" y1="78" x2="116" y2="78"></line></g><circle cx="100" cy="78" r="5" fill="none" stroke="#ff4d4d" stroke-width="1.5"></circle>
<text x="8" y="142" font-size="10" fill="#c9d4e2">placeholder · beam at crosshair</text></svg>"""


def session(m):
    cols = [
        ("Run", 9, ""), ("Sample", 12, ""), ("Collected", 10, "hs"), ("Processing", 23, ""),
        ("SG", 9, "hs"), ("Res. Å", 9, "n"), ("Compl. %", 9, "n hs"), ("CC½ out", 9, "n hs"), ("R-free", 10, "n"),
    ]
    used = ' <span class="chip ok" style="font-weight:500">used by DIMPLE</span>'

    def runs(items):
        """items: (program, settings, state chip, headline, link page or None, used by DIMPLE)"""
        rows = []
        for prog, settings, state, head, page, u in items:
            name = L(page, prog, m) if page else prog
            rows.append([f"{name}{used if u else ''}", f'<span class="sub">{settings}</span>', state, head])
        t = table([("Program", 34, ""), ("Settings", 24, "hs"), ("State", 14, ""), ("Result", 28, "")], rows)
        return f'<div class="xp"><div class="hd"><h3>Integration and processing runs</h3><a class="btn" href="#" style="min-height:28px;padding:2px 10px">Run again with other settings…</a></div>{t}</div>'

    def dimple_part(r, rfree, blobs, page=True, note=""):
        link = L("dimple", "Full result ›", m) if page else ""
        n = '<div class="kf">' + "".join(f"<div><b>{v}</b><span>{k}</span></div>" for v, k in ((r, "R-work"), (rfree, "R-free"), (blobs[0], blobs[1]))) + "</div>"
        return f'<div class="xp"><div class="hd"><h3>DIMPLE</h3>{link}</div>{n}{note}</div>'

    def wrap(rot, w, inner, crystal=True):
        cap = "At collection · beam at crosshair" if crystal else "At collection · no crystal seen in the beam"
        return f'<div class="xw"><figure>{snapshot(rot, w, crystal)}<figcaption>{cap}</figcaption></figure><div class="xg1">{inner}</div></div>'

    ok, run_, neg, wait = chip("ok", "succeeded"), chip("run", "scaling"), chip("warn", "negative"), chip("q", "waiting")
    ex13 = wrap(10, 1.0, runs([
        ("mxi-reduce", "defaults", ok, "I 2 3 · 1.26 Å · 100.0% · I/σ 17.9", "reduce", True),
        ("mxi-reduce", "cutoff 1.40 Å · J. Rivera", ok, "I 2 3 · 1.40 Å · 100.0% · I/σ 24.6", "reduce", False),
        ("xia2 (DIALS)", "defaults", ok, "I 2 3 · 1.28 Å · 99.9% · I/σ 16.8", "reduce", False),
    ]) + dimple_part("0.194", "0.202", ("3", "unmodelled blobs"),
        note='<p class="sub" style="margin:6px 0 0;font-size:12px">Free set from this reduction, not the model\'s: R-free reads low.</p>'))
    ex14 = wrap(35, 0.85, runs([
        ("mxi-reduce", "defaults", run_, "I 2 3 so far · 4 of 5 steps", "dataset", False),
        ("xia2 (DIALS)", "defaults", wait, "queued behind mxi-reduce", None, False),
    ]) + '<div class="xp"><h3>DIMPLE</h3><p class="sub" style="margin:0">Waiting: starts when mxi-reduce finishes.</p></div>')
    ex12 = wrap(-15, 1.1, runs([
        ("mxi-reduce", "defaults", ok, "I 2 3 · 1.34 Å · 100.0% · I/σ 15.2", "reduce", True),
    ]) + dimple_part("0.198", "0.211", ("1", "unmodelled blob")))
    ex11 = wrap(0, 1.0, runs([
        ("mxi-reduce", "defaults", neg, "no diffraction: 4 spots on 3,600 images", None, False),
    ]) + '<div class="xp"><h3>DIMPLE</h3><p class="sub" style="margin:0">Did not run: nothing to refine against.</p></div>', crystal=False)
    ex10 = wrap(50, 0.9, runs([
        ("mxi-reduce", "defaults", ok, "I 2 3 · 1.52 Å · 99.9% · I/σ 12.6", "reduce", True),
        ("mxi-reduce", "anomalous on · J. Rivera", ok, "I 2 3 · 1.52 Å · 99.8% · CCanom 0.09", "reduce", False),
    ]) + dimple_part("0.209", "0.226", ("0", "unmodelled blobs")))
    ex15 = wrap(80, 0.95, '<div class="xp"><h3>Integration and processing runs</h3><p class="sub" style="margin:0">None yet: mxi-reduce starts when collection ends.</p></div>')

    rows = [  # run, cells, expansion, open
        ("15", ["ins_c5", "11:06", chip("run", "collecting"), "", "", "", "", ""], ex15, False),
        (L("dataset", "14", m), ["ins_c4", "10:58", chip("run", "mxi: scaling"), '<span class="sub">I 2 3</span>', "", "", "", ""], ex14, False),
        (L("reduce", "13", m), ["ins_c3", "10:51", chip("ok", "mxi") + " " + chip("ok", "DIMPLE") + ' <span class="sub">+2</span>', "I 2 3", L("reduce", "1.26", m), "100.0", "0.31", L("dimple", "0.202", m)], ex13, True),
        ("12", ["ins_c2", "10:44", chip("ok", "mxi") + " " + chip("ok", "DIMPLE"), "I 2 3", "1.34", "100.0", "0.30", "0.211"], ex12, False),
        ("11", ["ins_c1", "10:37", chip("warn", "no diffraction")] + [""] * 5, ex11, False),
        ("10", ["ins_c0", "10:30", chip("ok", "mxi") + " " + chip("ok", "DIMPLE") + ' <span class="sub">+1</span>', "I 2 3", "1.52", "99.9", "0.33", "0.226"], ex10, False),
    ]

    def cls(opts):
        k = [x for x in ("n", "hs") if x in opts]
        return f' class="{" ".join(k)}"' if k else ""

    head = "".join(f'<th scope="col"{cls(o)} style="width:{w}%">{lab}</th>' for lab, w, o in cols)
    body = ""
    for i, (run, cells, ex, opn) in enumerate(rows):
        first = (f'<button class="tg" type="button" aria-expanded="{str(opn).lower()}" aria-controls="x{i}" '
                 f'aria-label="Show this run\'s details">{"▾" if opn else "▸"}</button>{run}')
        tds = "".join(f"<td{cls(cols[j + 1][2])}>{v or '<br>'}</td>" for j, v in enumerate(cells))
        body += f'<tr class="{"open" if opn else ""}"><td>{first}</td>{tds}</tr>'
        body += f'<tr class="ex" id="x{i}"{"" if opn else " hidden"}><td colspan="{len(cols)}">{ex}</td></tr>'
    script = ""
    if m == "html":
        script = """<script>document.querySelectorAll('.tg').forEach(b=>b.addEventListener('click',()=>{const r=document.getElementById(b.getAttribute('aria-controls'));const o=b.getAttribute('aria-expanded')!=='true';b.setAttribute('aria-expanded',o);b.textContent=o?'▾':'▸';r.hidden=!o;b.closest('tr').classList.toggle('open',o)}))</script>"""
    tbl = f'<div class="tb"><table class="t ses"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
    body = f"""<p class="crumb">J. Rivera · Birchwood Lab</p><div class="hd"><h1>Session on Beamline C</h1><span class="sub">started today 08:00 · 6 datasets</span></div>
<p class="sub" style="margin:4px 0 0">Opened from remote's card for run 13. Rows update as each step finishes. Open a row for its sample picture and every processing run.</p>
<section class="card">{tbl}<p class="sub" style="margin:8px 0 0;font-size:12px">The row shows the run DIMPLE used; +2 means two more processing runs. CC½ is the outer shell's. Resolution is the limit mxi chose (CC½ 0.3). R-free is DIMPLE's after refinement.</p></section>
<div class="g2"><section class="card"><h2>Projects</h2><dl class="kv"><dt>insulin-cubic</dt><dd>model <span class="mono">ins_ref.cif</span> · no reference free set · 14 results</dd></dl></section>
<section class="card"><h2>Earlier sessions</h2><dl class="kv"><dt>12 Nov</dt><dd>Beamline E · 22 datasets</dd><dt>3 Oct</dt><dd>Beamline C · 9 datasets</dd></dl></section></div>{script}"""
    return chrome(m, "session", "J. Rivera", body)


def dataset(m):
    steps = f"""<ol class="steps">
<li><span class="w">{chip('ok','done')}</span><b style="width:96px">find spots</b><span class="s">41,208 spots</span><span class="n">3 s</span></li>
<li><span class="w">{chip('ok','done')}</span><b style="width:96px">index</b><span class="s">96% indexed · I 2 3</span><span class="n">2 s</span></li>
<li><span class="w">{chip('ok','done')}</span><b style="width:96px">integrate</b><span class="s">mosaicity 0.06°</span><span class="n">18 s</span></li>
<li><span class="w">{chip('run','running')}</span><b style="width:96px">scale</b><span class="s">on studio-1</span><span class="n">6 s…</span></li>
<li><span class="w">{chip('q','to do')}</span><b style="width:96px">merge</b><span class="s"></span><span class="n"></span></li></ol>"""
    partial = """<div class="part"><p style="margin:0 0 6px;font-size:12px;font-weight:600;color:#1d58b0">IN PROGRESS, AFTER INTEGRATION</p>
<div class="kf"><div><b>I 2 3</b><span>space group (No. 197)</span></div><div><b>78.06 Å</b><span>a = b = c · α = β = γ = 90°</span></div><div><b>96%</b><span>spots indexed</span></div><div><b>0.06°</b><span>mosaicity (reflecting range esd)</span></div></div></div>"""
    events = table(
        [("Time", 16, "mono"), ("Event", 30, ""), ("Detail", 54, "")],
        [
            ['<span class="mono">10:59:43</span>', "job.step", "scale started"],
            ['<span class="mono">10:59:43</span>', "job.step", "integrate finished · mosaicity 0.06°"],
            ['<span class="mono">10:59:23</span>', "job.step", "index finished · I 2 3, 96% indexed"],
            ['<span class="mono">10:59:18</span>', "job.started", "mxi-reduce on studio-1, attempt 1"],
            ['<span class="mono">10:59:17</span>', "job.queued", "dimple-refine, waits for mxi-reduce"],
            ['<span class="mono">10:59:17</span>', "job.queued", "mxi-reduce (standard), rule reduce-when-complete"],
            ['<span class="mono">10:59:16</span>', "dataset.complete", "3,600 images"],
        ],
    )
    body = f"""<p class="crumb">{L('session','Birchwood Lab · Beamline C session',m)} › run 14</p>
<div class="hd"><h1>Run 14 · ins_c4</h1>{chip('ok','complete')}</div>
<p class="sub" style="margin:2px 0 0">Beamline C · images 1–3,600 · collected 10:58 · master file <span class="mono">ins_c4_master.h5</span></p>
<div class="g2"><section class="card"><div class="hd"><h2>mxi-reduce <span class="sub" style="font-weight:400">standard</span></h2>{chip('run','running 29 s')}</div>
<p class="sub" style="margin:-4px 0 8px">studio-1 · attempt 1 · queued 10:59:17 · started 10:59:18</p>{steps}{partial}
<p style="margin:10px 0 0"><button class="btn" type="button">Cancel job…</button> <span class="sub" style="font-size:12px">staff only</span></p></section>
<div><section class="card"><div class="hd"><h2>dimple-refine</h2>{chip('q','queued')}</div><p class="sub" style="margin:-4px 0 8px">Waits for mxi-reduce · rule dimple-after-reduce</p>
<dl class="kv"><dt>Model</dt><dd><span class="mono">ins_ref.cif</span> (project insulin-cubic)</dd><dt>Free set</dt><dd>the reduction's own: the project has no reference free set</dd></dl>
<div class="note">R-free will be shown as "free set not matched to the model". Upload the model's free set to the project to fix this for later datasets.</div></section>
<section class="card"><h2>Finished runs look like this</h2><p style="margin:0">Run 13 finished a few minutes ago: {L('reduce','mxi result',m)} · {L('dimple','DIMPLE result',m)}</p></section></div></div>
<section class="card"><div class="hd"><h2>Events for this dataset</h2><span class="sub">newest first · staff view</span></div>{events}</section>"""
    return chrome(m, "session", "J. Rivera", body)


def reduce_(m):
    oio = table(
        [("", 28, "row"), ("Overall", 24, "n"), ("Inner", 24, "n"), ("Outer", 24, "n")],
        [
            ["Resolution (Å)", "39.03–1.26", "39.03–5.63", "1.28–1.26"],
            ["Reflections, unique", "21,422", "262", "1,048"],
            ["Completeness (%)", "100.0", "99.6", "99.7"],
            ["Multiplicity", "20.4", "20.9", "18.7"],
            ["I/σ(I)", "17.9", "71.4", "0.8"],
            ["CC½", "0.999", "0.999", "0.31"],
            ["Rmeas", "0.079", "0.036", "2.86"],
            ["Rpim", "0.018", "0.008", "0.66"],
            ["Anom. completeness (%)", "100.0", "99.8", "99.6"],
            ["CCanom", "0.12", "0.41", "0.00"],
        ],
    )
    by = table(
        [("Low Å", 12, "n"), ("High Å", 12, "n"), ("Compl. %", 14, "n"), ("Mult.", 12, "n"), ("I/σ(I)", 14, "n"), ("Rmeas", 18, "n"), ("CC½", 18, "n")],
        [[f"{a:.2f}", f"{b:.2f}", f"{c:.1f}", f"{d:.1f}", f"{e:.1f}", f"{f:.3f}", f"{g:.3f}"] for a, b, c, d, e, f, g in SHELLS],
    )
    files = table(
        [("Role", 18, ""), ("File", 26, ""), ("Size", 14, "n"), ("sha256", 26, "hs"), ("", 16, "")],
        [
            ["merged", '<span class="mono">merged.mtz</span>', "1.4 MB", '<span class="mono">3f9a0c…e21b</span>', '<a href="#">Download</a>'],
            ["unmerged", '<span class="mono">scaled.mtz</span>', "62.0 MB", '<span class="mono">b2107d…9a40</span>', '<a href="#">Download</a>'],
            ["log", '<span class="mono">mxi.log</span>', "84 KB", '<span class="mono">77c05e…31fd</span>', '<a href="#">View</a>'],
        ],
    )
    body = f"""<p class="crumb">{L('session','Birchwood Lab · Beamline C session',m)} › {L('session','run 13 · ins_c3',m)} › mxi-reduce result</p>
<div class="hd"><h1>I 2 3 · 1.26 Å</h1><span>{chip('ok','succeeded')} <a class="btn p" href="#" style="margin-left:8px">Download merged.mtz</a></span></div>
<p class="sub" style="margin:2px 0 0">mxi-reduce, standard · finished 10:52 in 33 s · a = b = c = 78.06(1) Å, α = β = γ = 90° · next: {L('dimple','DIMPLE result',m)}</p>
<div class="kf" style="margin-top:12px"><div><b>1.26 Å</b><span>limit: CC½ falls to 0.3</span></div><div><b>100.0%</b><span>completeness</span></div><div><b>20.4</b><span>multiplicity</span></div><div><b>0.31</b><span>CC½, outer shell</span></div><div><b>17.9</b><span>I/σ(I), overall</span></div></div>
<div class="g2"><section class="card"><h2>Overall, inner and outer shells</h2>{oio}</section>
<div><section class="card"><h2>Symmetry</h2><dl class="kv"><dt>Space group</dt><dd>I 2 3 (No. 197), in the merged file's setting</dd><dt>Laue group</dt><dd>m-3</dd><dt>Alternatives</dt><dd>I 2<sub>1</sub> 3 (No. 199)</dd></dl>
<div class="note">I 2 3 and I 2<sub>1</sub> 3 have the same systematic absences, so the data cannot tell them apart. Both are listed; the page does not rank them.</div></section>
<section class="card"><h2>Processing</h2><dl class="kv"><dt>Images</dt><dd>1–3,600 used, none rejected</dd><dt>Indexed</dt><dd>96% of spots</dd><dt>Mosaicity</dt><dd>0.06° <span class="sub">(xds.reflecting_range_esd)</span></dd><dt>Distance</dt><dd>150.21 mm <span class="sub">(header 150.00)</span></dd><dt>Beam centre</dt><dd>156.38, 164.02 mm <span class="sub">(header 156.20, 164.10)</span></dd><dt>Wilson B</dt><dd>14.8 Å²</dd><dt>Time</dt><dd>spots 3 s · index 2 s · integrate 18 s · scale 6 s · merge 4 s</dd></dl></section></div></div>
<section class="card"><div class="hd"><h2>CC½ and I/σ(I) by resolution</h2><span class="sub">display block: plot</span></div>
<div class="g2"><div>{plot_svg('cc','CC½',1.0,threshold=0.3)}</div><div>{plot_svg('isig','I/σ(I)',80,log=True,color='#13704b')}</div></div></section>
<section class="card"><div class="hd"><h2>Statistics by resolution</h2><span class="sub">display block: table</span></div>{by}</section>
<section class="card"><h2>Files</h2>{files}</section>
<section class="card"><h2>How it was made</h2><dl class="kv"><dt>Pipeline</dt><dd>mxi-reduce 0.4.0 with mxi 1.3.5</dd><dt>Settings</dt><dd>defaults (resolution by CC½ 0.3)</dd><dt>Ran on</dt><dd>studio-1, attempt 1, 10:51:56–10:52:29</dd><dt>Asked by</dt><dd>rapd3, rule reduce-when-complete</dd><dt>Input</dt><dd><span class="mono">ins_c3_master.h5</span>, images 1–3,600, 37 files hashed</dd>
<dt>Record hash</dt><dd class="mono">9c41d2…07ae</dd><dt>Input hash</dt><dd class="mono">0e7b55…c3d9</dd><dt>Ledger</dt><dd>entry 1,204 · head published 06:00</dd></dl>
<p style="margin:10px 0 0"><button class="btn" type="button">Show verify command</button></p></section>"""
    return chrome(m, "session", "J. Rivera", body)


def dimple(m):
    blobs = table(
        [("#", 6, "n"), ("Score", 12, "n"), ("Peak σ", 12, "n"), ("Vol. Å³", 12, "n"), ("Nearest residues", 38, ""), ("x, y, z Å", 20, "hs")],
        [
            ["1", "21.3", "5.1", "14", "GLU B13 3.1 Å · HIS B10 4.2 Å", '<span class="mono">12.4 31.0 8.7</span>'],
            ["2", "11.8", "4.6", "9", "ASN A21 2.8 Å", '<span class="mono">20.9 18.2 −3.6</span>'],
            ["3", "8.4", "4.3", "7", "TYR A14 3.4 Å · GLN A15 3.9 Å", '<span class="mono">5.3 24.7 14.1</span>'],
        ],
    )
    viewer = """<svg viewBox="0 0 420 300" width="100%" role="img" aria-label="Illustration of the 3D viewer: a stick model with density mesh around blob 1" style="display:block;background:#0f1722;border-radius:8px">
<g stroke="#5b8bd6" stroke-width="1" fill="none" opacity=".7"><path d="M150 120c20-30 70-35 95-10s20 70-15 85-90 5-85-35"></path><path d="M160 128c18-22 58-26 78-6s15 56-12 68-74 4-70-30"></path><path d="M60 200c30-20 60 10 40 35s-60 10-40-35"></path><path d="M300 210c25-15 55 5 40 30s-50 10-40-30"></path></g>
<g stroke="#38c172" stroke-width="1.3" fill="none"><path d="M185 140c10-12 32-12 38 2s-6 28-22 26-24-16-16-28"></path><path d="M190 146c7-8 22-8 26 2s-4 19-15 18-17-11-11-20"></path></g>
<g stroke="#e0c25a" stroke-width="3" stroke-linecap="round"><path d="M70 90l40 25 35-10 30 30 40-5 35 35 50-10"></path><path d="M110 115l-5 40 30 25"></path><path d="M215 165l-10 45 30 30"></path><path d="M300 215l30 20 40-15"></path></g>
<g stroke="#e36b6b" stroke-width="3" stroke-linecap="round"><path d="M145 105l10-22"></path><path d="M255 175l18-14"></path></g>
<circle cx="205" cy="152" r="4" fill="#38c172"></circle>
<text x="12" y="22" font-size="12" fill="#c9d4e2">UglyMol · centred on blob 1</text><text x="12" y="286" font-size="11" fill="#8fa1b8">2mFo–DFc 1.0σ (blue) · mFo–DFc +3.0σ (green)</text></svg>"""
    body = f"""<p class="crumb">{L('session','Birchwood Lab · Beamline C session',m)} › {L('session','run 13 · ins_c3',m)} › dimple-refine result</p>
<div class="hd"><h1>R 0.194 · R-free 0.202</h1>{chip('ok','succeeded')}</div>
<p class="sub" style="margin:2px 0 0">dimple-refine · finished 10:52 in 14 s · built on the {L('reduce','mxi-reduce result of run 13',m)}</p>
<div class="kf" style="margin-top:12px"><div><b>0.312 → 0.194</b><span>R-work, before → after</span></div><div><b>0.318 → 0.202</b><span>R-free, before → after</span></div><div><b>1.26 Å</b><span>resolution used</span></div><div><b>3</b><span>unmodelled blobs</span></div></div>
<div class="note"><b>Free set not matched to the model.</b> DIMPLE used the reduction's own free flags, but <span class="mono">ins_ref.cif</span> was refined against another free set, so R-free reads low. Upload the model's free set to project insulin-cubic to have it copied and extended for later datasets.</div>
<div class="g2"><section class="card"><div class="hd"><h2>Unmodelled blobs</h2><span class="sub">largest score first</span></div>{blobs}
<p class="sub" style="margin:8px 0 0;font-size:12px">No verdict on binding: judge from the density. Choose a blob to centre the viewer on it.</p></section>
<section class="card"><div class="hd"><h2>Model and maps</h2><span class="sub">display block: viewer3d</span></div>{viewer}</section></div>
<section class="card"><div class="hd"><h2>DIMPLE</h2><span class="sub">display block: keyvalue</span></div><dl class="kv"><dt>Model</dt><dd><span class="mono">ins_ref.cif</span>, project insulin-cubic</dd><dt>Placed by</dt><dd>rigid body (REFMAC)</dd><dt>Free set</dt><dd>fresh: the reduction's flags</dd><dt>RMSD bonds</dt><dd>0.011 Å</dd><dt>RMSD angles</dt><dd>1.62°</dd><dt>Refinement cycles</dt><dd>8</dd></dl></section>
<section class="card"><h2>Files</h2>{table([("Role",24,""),("File",30,""),("Size",14,"n"),("",32,"")],[["model",'<span class="mono">final.cif</span>',"212 KB",'<a href="#">Download</a>'],["map_coefficients",'<span class="mono">final.mtz</span>',"2.6 MB",'<a href="#">Download</a>'],["log",'<span class="mono">dimple.log</span>',"31 KB",'<a href="#">View</a>']])}</section>
<section class="card"><h2>How it was made</h2><dl class="kv"><dt>Pipeline</dt><dd>dimple-refine 0.4.0 with DIMPLE 2.6 (CCP4 9)</dd><dt>Ran on</dt><dd>ccp4-a, attempt 1</dd><dt>Asked by</dt><dd>rapd3, rule dimple-after-reduce</dd><dt>Inputs</dt><dd>{L('reduce','mxi-reduce result',m)}, role merged · <span class="mono">ins_ref.cif</span> (sha256 5a17…)</dd><dt>Record hash</dt><dd class="mono">5d0244…b81c</dd><dt>Ledger</dt><dd>entry 1,205</dd></dl></section>"""
    return chrome(m, "session", "J. Rivera", body)


def pool(m):
    workers = table(
        [("Worker", 12, ""), ("State", 12, ""), ("Heartbeat", 10, "n hs"), ("Takes (rank)", 24, ""), ("Has", 16, "hs"), ("Now", 26, "")],
        [
            ["studio-1", chip("run", "busy"), "1 s", "mxi-reduce (1) · dimple-refine (2)", "24 cores · GPU", f'{L("dataset","run 14",m)} · scale, 6 s'],
            ["gpu-a", chip("ok", "idle"), "2 s", "mxi-reduce (1)", "32 cores · GPU", "idle since 10:53"],
            ["ccp4-a", chip("run", "busy"), "3 s", "dimple-refine (1)", "16 cores", "Beamline E, run 6 · refine, 9 s"],
            ["mini-hub", chip("ok", "idle"), "2 s", "mxi-reduce (3)", "10 cores", "idle since 10:47"],
            ["gpu-b", chip("bad", "gone"), "—", "mxi-reduce (1)", "32 cores · GPU", "no heartbeat since 09:14"],
        ],
    )
    versions = table(
        [("Program", 20, ""), ("Version", 18, ""), ("Workers", 40, ""), ("Site minimum", 22, "hs")],
        [
            ["mxi", "1.3.5", "studio-1, gpu-a, mini-hub, gpu-b", "1.3.0"],
            ["DIMPLE", "2.6", "studio-1, ccp4-a", "2.6"],
            ["CCP4", "9.0.004", 'ccp4-a <span class="warn">· changed 08:02</span>', ""],
        ],
    )
    body = f"""<p class="crumb">Staff</p><div class="hd"><h1>Pool</h1><span class="sub">5 workers · 4 up</span></div>
<div class="kf" style="margin-top:12px"><div><b>3 · 2 free</b><span>workers taking mxi-reduce</span></div><div><b>0 waiting</b><span>mxi-reduce jobs</span></div><div><b>2 · 0 free</b><span>workers taking dimple-refine</span></div><div><b>1 waiting</b><span>dimple-refine: run 14's, for its mxi-reduce</span></div></div>
<section class="card"><h2>Workers</h2>{workers}</section>
<section class="card"><h2>Programs and versions</h2>{versions}</section>
<section class="card"><div class="hd"><h2>Administration</h2><span class="sub">administrators only</span></div><p style="margin:0 0 10px">Adding a worker shows a one-time join token, good for 24 hours, to use on the worker's own machine.</p>
<button class="btn p" type="button">Add worker…</button> <button class="btn" type="button">Remove gpu-b…</button></section>"""
    return chrome(m, "pool", "staff · R. Okoye", body)


GUIDE = [
    ("status", "Staff's beamline status", "Staff's start page: both beamlines at a glance, whether processing keeps up, and what needs attention.",
     ["One column per beamline; on a phone they stack.", "The tiles at the top answer 'is processing keeping up?'", "'Needs attention' gathers failed, lost and refused, each with its reason."]),
    ("session", "A user's current session", "Where a user lands, usually from remote's card. Rows update live through the shift.",
     ["Run 14 is still processing; run 13 is done; run 11 is a negative result shown in words.", "Each row opens to the sample picture at collection and every integration or processing run on its data, with the one DIMPLE used marked. Run 13 is open.", "On a phone, less-needed columns drop out and Res. and R-free stay."]),
    ("dataset", "Live processing of a dataset", "Run 14 while mxi is scaling and DIMPLE waits for it.",
     ["Steps tick off as job.step events arrive, with times.", "The dashed box is the partial summary, drawn by the same renderer as a finished result.", "The DIMPLE card says in advance that the free set will not match the model."]),
    ("reduce", "An mxi reduction result", "Insulin (zenodo 8376818): I 2 3, 1.26 Å. The reduce/1 view, then the pipeline's blocks, files and provenance.",
     ["The headline is what a user came for: space group, resolution and why that limit.", "I 2 3 vs I 21 3 is shown as an honest ambiguity, not ranked.", "The plots and the shell table are display blocks; the page needs no mxi-specific code."]),
    ("dimple", "A DIMPLE result", "R/R-free 0.194/0.202 on the insulin data, with the reduction's own free set.",
     ["The free-set warning sits right under R-free, because it changes how R-free reads.", "Blobs come with nearest residues and no verdict on binding.", "The viewer panel stands in for RAPD 2's UglyMol component."]),
    ("pool", "The pool", "Staff's view of every machine and what it is doing.",
     ["Each worker's pipelines and ranks, heartbeat age and current step.", "A gone worker stays listed in red with when it was last heard.", "A version change is flagged; administrator actions are at the bottom."]),
]


def overview(m):
    cards = ""
    for page, title, what, points in GUIDE:
        lis = "".join(f"<li>{p}</li>" for p in points)
        cards += f"""<section class="card"><h2>{L(page, title, m)}</h2><p style="margin:0 0 6px" class="sub">{what}</p><ul style="margin:0;padding-left:18px">{lis}</ul></section>"""
    phone = ""
    if m == "dc":
        phone = '<p class="sub" style="margin:10px 0 0">The last two artboards show the session and the DIMPLE result at phone width (390 px).</p>'
    body = f"""<p class="crumb">Mockups</p><h1>rapd3's website: mockups for review</h1>
<p class="sub" style="max-width:760px;margin:6px 0 0">Static pages made from <span class="mono">docs/research/rapd3-web-design.md</span>. Results use the public insulin test dataset (zenodo 8376818); beamlines, groups, people, samples and machines are made up. Every page also works at phone width.</p>{phone}
<div class="g2">{cards}</div>"""
    return chrome(m, "", "", body)


PAGES = {
    "index": ("rapd3 mockups", overview),
    "status": ("Beamline status", status),
    "session": ("Session", session),
    "dataset": ("Run 14 live", dataset),
    "reduce": ("mxi result", reduce_),
    "dimple": ("DIMPLE result", dimple),
    "pool": ("Pool", pool),
}


def write_html():
    for page, (title, fn) in PAGES.items():
        doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>rapd3 · {title}</title><style>{CSS}</style></head><body>{fn('html')}</body></html>
"""
        (HTML / f"{page}.html").write_text(doc)


HTML.mkdir(exist_ok=True)
write_html()
