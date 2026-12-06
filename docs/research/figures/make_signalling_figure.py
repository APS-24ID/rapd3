"""Draw the rapd3 Redis signalling figure as SVG.

Usage: python3 make_signalling_figure.py rapd3-redis-signalling.svg
Then:  rsvg-convert -z 2 -o rapd3-redis-signalling.png rapd3-redis-signalling.svg
"""
import sys
out = sys.argv[1]
F = "font-family:'Helvetica Neue',Helvetica,Arial,sans-serif"
M = "font-family:Menlo,'DejaVu Sans Mono',monospace"
INK, MUTED = '#2C2C2A', '#5F5E5A'
REDIS, HTTP = '#D85A30', '#378ADD'
R = {'purple': ('#EEEDFE', '#534AB7', '#3C3489'), 'teal': ('#E1F5EE', '#0F6E56', '#085041'),
     'gray': ('#F1EFE8', '#5F5E5A', '#444441')}
W, H = 900, 1100
o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="{F}">',
     '<title>rapd3 Redis signalling</title>', f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>', '<defs>']
for k, c in [('r', REDIS), ('h', HTTP), ('m', MUTED)]:
    o.append(f'<marker id="a{k}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
             f'<path d="M2 1L8 5L2 9" fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></marker>')
o.append('</defs>')

def text(x, y, t, size=12, weight=400, fill=INK, anchor='start', mono=False):
    st = f' style="{M}"' if mono else ''
    t = t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    o.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" dominant-baseline="central" font-size="{size}" font-weight="{weight}" fill="{fill}"{st}>{t}</text>')
def line(d, col, mk, dash='', w=1.6, both=False):
    da = f' stroke-dasharray="{dash}"' if dash else ''
    ms = f' marker-start="url(#a{mk})"' if both else ''
    o.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{w}"{da}{ms} marker-end="url(#a{mk})"/>')
def box(ramp, x, y, w, h, title, sub):
    f, s, t = R[ramp]
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{f}" stroke="{s}" stroke-width="0.9"/>')
    cy = y + (24 if h > 70 else h/2 - 8)
    text(x+w/2, cy, title, 14, 600, t, 'middle')
    text(x+w/2, cy+18, sub, 11.5, 400, s, 'middle')
def pill(x, y, w, name, types, key=False):
    da = ' stroke-dasharray="4 3"' if key else ''
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="40" rx="7" fill="#FAECE7" stroke="{REDIS}" stroke-width="1"{da}/>')
    text(x+10, y+13, name, 12, 700, '#712B13', mono=True)
    text(x+10, y+29, types, 10.5, 400, '#993C1D')

text(24, 30, 'rapd3 Redis signalling', 19, 600)
text(24, 52, 'Every message: type, v, msg_id, at, from, and a JSON body. Coral is a Redis stream or key; blue is HTTP.', 12.5, 400, MUTED)

# ---------- Panel A: who writes and reads each stream ----------
text(24, 86, 'Who writes and reads each stream', 14, 600)
box('teal', 20, 112, 140, 56, 'Sender', 'at the beamline')
box('teal', 20, 192, 140, 56, 'Feed adapter', 'people, samples')
box('purple', 20, 272, 140, 56, 'rapd3 process', 'command line')
box('purple', 400, 112, 130, 240, 'Hub', 'store, planner, log')
box('purple', 760, 112, 130, 240, 'Worker', 'can share a machine')
text(465, 190, 'decides what', 11.5, 400, '#534AB7', 'middle'); text(465, 206, 'runs and where', 11.5, 400, '#534AB7', 'middle')
text(825, 190, 'runs one job', 11.5, 400, '#534AB7', 'middle'); text(825, 206, 'at a time', 11.5, 400, '#534AB7', 'middle')

pill(205, 120, 160, 'signals', 'signal.dataset, 6 states')
pill(205, 200, 160, 'records', 'record.upsert, .retire')
line('M160 140 H203', REDIS, 'r'); line('M365 140 H398', REDIS, 'r')
line('M160 220 H203', REDIS, 'r'); line('M365 220 H398', REDIS, 'r')
line('M160 300 H398', HTTP, 'h'); text(280, 290, 'HTTP, signed in', 11, 400, HTTP, 'middle')

pill(560, 120, 170, 'jobs:<worker>', 'job.offer')
pill(560, 172, 170, 'control:<worker>', 'job.cancel, job.recorded')
pill(560, 224, 170, 'worker-events:<w>', 'ready, claimed, progress, finished')
pill(560, 276, 170, 'hb:<worker>  key', 'renewed 5 s, expires 15 s', key=True)
line('M530 140 H558', REDIS, 'r'); line('M730 140 H758', REDIS, 'r')
line('M530 192 H558', REDIS, 'r'); line('M730 192 H758', REDIS, 'r')
line('M758 244 H732', REDIS, 'r'); line('M560 244 H532', REDIS, 'r')
line('M758 296 H732', REDIS, 'r'); line('M560 296 H532', REDIS, 'r')
line('M758 338 H532', HTTP, 'h'); text(645, 328, 'HTTP: result files', 11, 400, HTTP, 'middle')

pill(385, 384, 160, 'events', 'event.<kind>, kept 7 days')
line('M465 352 V382', REDIS, 'r')
box('gray', 200, 462, 130, 46, 'remote', 'necat-stats; from M6')
box('teal', 345, 462, 130, 46, 'Copier', "users' directories")
box('gray', 490, 462, 150, 46, 'Read-only readers', 'their own group')
line('M465 424 V440 H265 V460', REDIS, 'r'); line('M410 440 V460', REDIS, 'r'); line('M465 440 H565 V460', REDIS, 'r')
box('gray', 20, 462, 140, 46, 'Web page, agents', 'filtered by group')
line('M400 346 H90 V460', HTTP, 'h'); text(110, 438, 'SSE', 11, 400, HTTP)
o.append(f'<line x1="20" y1="530" x2="880" y2="530" stroke="#D3D1C7"/>')

# ---------- Panel B: one dataset, start to finish ----------
text(24, 556, 'One dataset, start to finish', 14, 600)
L = {'Sender': 110, 'Hub': 340, 'Worker': 570, 'Consumers': 790}
ramps = {'Sender': 'teal', 'Hub': 'purple', 'Worker': 'purple', 'Consumers': 'gray'}
for n, x in L.items():
    f, s, t = R[ramps[n]]
    o.append(f'<rect x="{x-65}" y="574" width="130" height="30" rx="6" fill="{f}" stroke="{s}" stroke-width="0.9"/>')
    text(x, 589, n, 13, 600, t, 'middle')
    o.append(f'<line x1="{x}" y1="604" x2="{x}" y2="1055" stroke="#B4B2A9" stroke-dasharray="2 3"/>')
y0, dy = 628, 27
rows = [
    ('Sender', 'Hub', 'signal.dataset  anticipated', REDIS, '5 3', 'optional: the hub prepares'),
    ('Sender', 'Hub', 'started, progress …', REDIS, '5 3', 'optional: shown as collecting'),
    ('Sender', 'Hub', 'signal.dataset  complete', REDIS, '', None),
    ('Hub', 'Consumers', 'event dataset.complete', REDIS, '', None),
    ('Worker', 'Hub', 'worker.ready', REDIS, '', None),
    ('Hub', 'Worker', 'job.offer  on jobs:<worker>', REDIS, '', None),
    ('Worker', 'Hub', 'job.claimed', REDIS, '', None),
    ('Hub', 'Consumers', 'event job.started', REDIS, '', None),
    ('Worker', 'Hub', 'job.progress  each step', REDIS, '', None),
    ('Hub', 'Consumers', 'event job.step', REDIS, '', None),
    ('Worker', 'Hub', 'upload result files', HTTP, '', None),
    ('Worker', 'Hub', 'job.finished', REDIS, '', None),
    ('Hub', 'Worker', 'job.recorded', REDIS, '', None),
    ('Worker', 'Worker', 'then acknowledge the offer', MUTED, '', None),
    ('Hub', 'Consumers', 'event job.finished (answer)', REDIS, '', None),
    ('Worker', 'Hub', 'worker.ready', REDIS, '', None),
]
for i, (a, b, lab, col, dash, note) in enumerate(rows):
    y = y0 + i*dy
    xa, xb = L[a], L[b]
    mk = {REDIS: 'r', HTTP: 'h', MUTED: 'm'}[col]
    bold = 700 if 'answer' in lab else 400
    if a == b:
        line(f'M{xa+5} {y-6} H{xa+34} V{y+6} H{xa+7}', col, mk, w=1.3)
        text(xa+42, y, lab, 11.5, 400, MUTED)
        continue
    d = 3 if xb > xa else -3
    line(f'M{xa+d} {y+5} H{xb-d}', col, mk, dash)
    if b == 'Consumers':
        text(L['Worker']+22, y-5, lab, 11.5, bold, INK, mono=True)
    else:
        text((xa+xb)/2, y-5, lab, 11.5, bold if col != HTTP else 500, INK if col != HTTP else HTTP, 'middle', mono=(col != HTTP))
    if note:
        text(L['Hub']+12, y+5, note, 11, 400, MUTED)
# the job's run on the worker, and the heartbeat alongside it
ys, ye = y0 + 5*dy + 5, y0 + 13*dy + 6
o.append(f'<rect x="{L["Worker"]-5}" y="{ys}" width="10" height="{ye-ys}" fill="#EEEDFE" stroke="#534AB7" stroke-width="0.8"/>')
hb1, hb2 = y0 + 4*dy, y0 + 15*dy + 8
o.append(f'<line x1="{L["Worker"]+13}" y1="{hb1}" x2="{L["Worker"]+13}" y2="{hb2}" stroke="{REDIS}" stroke-width="2" stroke-dasharray="1 4" stroke-linecap="round"/>')
yb = y0 + 16*dy + 6
text(L['Worker'], yb, 'hb:<worker> renewed every 5 s throughout; if it lapses the job is lost', 11, 400, '#993C1D', 'middle')
text(24, H-14, 'Lost and cancelled jobs, retention and the rules for repeated or late messages are in rapd3-redis-signalling.md.', 11, 400, MUTED)
o.append('</svg>')
open(out, 'w').write('\n'.join(o) + '\n')
