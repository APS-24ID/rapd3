"""Draw the figure of RAPD3's first deliverables as SVG.

Usage: python3 make_deliverables_figure.py rapd3-first-deliverables.svg
Then:  rsvg-convert -z 2 -o rapd3-first-deliverables.png rapd3-first-deliverables.svg
"""
import sys
out = sys.argv[1]
F = "font-family:'Helvetica Neue',Helvetica,Arial,sans-serif"
INK, MUTED, RULE = '#2C2C2A', '#5F5E5A', '#B4B2A9'
SIG = '#BA7517'                      # signals in and out
MXI, DIM, OFF = '#D85A30', '#378ADD', '#5F5E5A'
W, H = 820, 676
o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="{F}">',
     "<title>RAPD3's first deliverables</title>", f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>', '<defs>']
for k, c in [('m', MUTED), ('s', SIG)]:
    o.append(f'<marker id="a{k}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
             f'<path d="M2 1L8 5L2 9" fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></marker>')
o.append('</defs>')
def text(x, y, t, size=12, weight=400, fill=INK, anchor='start', base='central'):
    o.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" dominant-baseline="{base}" font-size="{size}" font-weight="{weight}" fill="{fill}">{t}</text>')
def path(d, col, w=1.6, dash='', mk='m'):
    da = f' stroke-dasharray="{dash}"' if dash else ''
    o.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{w}"{da} marker-end="url(#a{mk})"/>')

text(24, 30, 'What RAPD3 delivers first – fast data quality and ligand assessment', 19, 600)
text(24, 52, 'Both lines of work start when the data-ready signal arrives; every result is signalled out.', 12.5, 400, MUTED)

# Inside RAPD3
RX1, RY1, RX2, RY2 = 168, 66, 646, 492
o.append(f'<rect x="{RX1}" y="{RY1}" width="{RX2-RX1}" height="{RY2-RY1}" rx="10" fill="#FDF6E9" stroke="#E5C98F"/>')
text(RX1+10, RY1+13, 'RAPD3', 12, 600, '#854F0B')

# Outside: signal in and results out
def outside(x, y, w, h, title, lines):
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#F1EFE8" stroke="{MUTED}" stroke-width="0.75"/>')
    text(x+w/2, y+18, title, 13.5, 600, INK, 'middle')
    for i, t in enumerate(lines):
        text(x+w/2, y+38+i*16, t, 11.5, 400, MUTED, 'middle')
outside(14, 220, 136, 92, 'Data ready', ['from the beamline', "(NE-CAT's sender)", 'or rapd3 process'])
outside(666, 220, 140, 92, 'Results out', ['collection software,', 'remote, web page,', "users' directories"])

# Lanes
def lane(y, label, sub, dashed=False):
    text(186, y, label, 12.5, 600, INK)
    text(186+54, y, sub, 12, 400, MUTED)
def chip(x, y, t, acc):
    w = len(t)*5.9 + 32
    o.append(f'<rect x="{x}" y="{y-10}" width="{w}" height="20" rx="10" fill="#FFFFFF" stroke="{acc}" stroke-width="0.9"/>')
    # a small processor glyph: square with pins
    gx, gy = x+9, y-5
    o.append(f'<rect x="{gx}" y="{gy}" width="10" height="10" rx="1.5" fill="none" stroke="{acc}" stroke-width="1.1"/>')
    for k in (3, 7):
        o.append(f'<path d="M{gx+k} {gy-2} v2 M{gx+k} {gy+10} v2 M{gx-2} {gy+k} h2 M{gx+10} {gy+k} h2" stroke="{acc}" stroke-width="1"/>')
    text(x+25, y, t, 11, 500, INK)
    return x + w
def card(x, y, w, h, n, title, head, lines, acc, fill, dashed=False, chips=()):
    da = ' stroke-dasharray="6 4"' if dashed else ''
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{fill}" stroke="{acc}" stroke-width="1.5"{da}/>')
    o.append(f'<circle cx="{x+22}" cy="{y+22}" r="12" fill="{acc}"/>')
    text(x+22, y+22, n, 13, 700, '#FFFFFF', 'middle')
    text(x+42, y+22, title, 14, 600)
    text(x+14, y+54, head, 26 if len(head) < 6 else 19, 700, acc)
    for i, t in enumerate(lines):
        text(x+14, y+78+i*16, t, 11.5)
    cx = x+14
    for c in chips:
        cx = chip(cx, y+h-20, c, acc) + 6
lane(96, 'Phase 1', '· first priority · GPU and CCP4 machines beside the beamline')
card(186, 110, 196, 140, '1', 'mxi integration', '30 s', ['from data ready to result'], MXI, '#FAECE7', chips=['GPU server'])
card(432, 110, 196, 140, '2', 'DIMPLE', 'Full run, fast', ['normal refinement,', 'as fast as possible'], DIM, '#E6F1FB', chips=['CCP4, many cores'])
path('M384 150 H428', MUTED)
text(406, 140, 'merged', 10.5, 400, MUTED, 'middle')
lane(288, 'Phase 2', '· lower priority · machines on storage outside the local network')
card(186, 300, 442, 140, '3', 'Offloaded integration', 'Every pipeline', ['XDS, xia2, DIALS and autoPROC side by side once the data are copied out;', 'never holds up 1 or 2'], OFF, '#F1EFE8', True, chips=['CPU servers', 'GPU nodes', 'any machine on that storage'])
text(186, 462, 'Machines differ: each says which jobs it takes, what it has and which storage', 11.5, 400, '#854F0B')
text(186, 478, 'it reads, and the hub hands it only work that matches.', 11.5, 400, '#854F0B')

# Signal in: fork to both lanes at once
path('M150 266 H164', SIG, 1.8, '', 's')
o.append(f'<path d="M164 162 V370" fill="none" stroke="{SIG}" stroke-width="1.8"/>')
path('M164 162 H182', SIG, 1.8, '', 's')
path('M164 370 H182', SIG, 1.8, '', 's')
o.append(f'<circle cx="164" cy="266" r="3" fill="{SIG}"/>')
# Signals out: one per result
o.append(f'<path d="M284 250 V268 H654" fill="none" stroke="{SIG}" stroke-width="1.8"/>')
o.append(f'<path d="M628 162 H654 V370 H628" fill="none" stroke="{SIG}" stroke-width="1.8"/>')
path('M654 266 H662', SIG, 1.8, '', 's')
for x, y in [(284, 268), (654, 162), (654, 370)]:
    o.append(f'<circle cx="{x}" cy="{y}" r="3" fill="{SIG}"/>')

# Timeline for one dataset (axis not to scale)
ty = 526
text(24, ty, 'One dataset, from the data-ready signal', 13, 600)
text(300, ty, '(time axis not to scale)', 12, 400, MUTED)
X0, X30, XD, XC, XB, XEND = 90, 230, 440, 170, 480, 790
def bar(y, a, b, fill, stroke, lab, tc, dash=''):
    da = f' stroke-dasharray="{dash}"' if dash else ''
    o.append(f'<rect x="{a}" y="{y}" width="{b-a}" height="22" rx="4" fill="{fill}" stroke="{stroke}" stroke-width="1.2"{da}/>')
    text(a+8, y+11, lab, 12, 500, tc)
r1, r2 = ty+22, ty+54
bar(r1, X0, X30, MXI, MXI, 'mxi', '#FFFFFF')
bar(r1, X30+4, XD, DIM, DIM, 'DIMPLE, full refinement', '#FFFFFF')
bar(r2, X0, XC, '#FFFFFF', OFF, 'copy out', MUTED, '3 3')
bar(r2, XC+4, XEND, '#F1EFE8', OFF, 'XDS · xia2 · DIALS · autoPROC, lower priority', INK, '5 3')
text(24, r1+11, 'Phase 1', 12, 600, MUTED)
text(24, r2+11, 'Phase 2', 12, 600, MUTED)
# signal markers: in at 0, out at each result
def diamond(x, y):
    o.append(f'<path d="M{x} {y-6} L{x+6} {y} L{x} {y+6} L{x-6} {y} Z" fill="{SIG}" stroke="#FFFFFF" stroke-width="1"/>')
for x, y in [(X0, r1+11), (X0, r2+11), (X30, r1+11), (XD, r1+11), (XEND, r2+11)]:
    diamond(x, y)
ay = ty + 100
o.append(f'<line x1="{X0}" y1="{ay}" x2="{XB-6}" y2="{ay}" stroke="{MUTED}"/>')
o.append(f'<line x1="{XB+6}" y1="{ay}" x2="{XEND}" y2="{ay}" stroke="{MUTED}" marker-end="url(#am)"/>')
for dx in (-6, 2):
    o.append(f'<line x1="{XB+dx}" y1="{ay+6}" x2="{XB+dx+4}" y2="{ay-6}" stroke="{MUTED}"/>')
for x, l1, l2 in [(X0, '0', 'signal in'), (X30, '30 s', 'mxi result out'), (XD, 'minutes', 'DIMPLE result out'), (XEND, 'later', 'each result out')]:
    o.append(f'<line x1="{x}" y1="{ay-4}" x2="{x}" y2="{ay+4}" stroke="{MUTED}"/>')
    anc = 'end' if x == XEND else ('start' if x == X0 else 'middle')
    text(x, ay+16, l1, 12, 600, INK, anc)
    text(x, ay+31, l2, 11.5, 400, MUTED, anc)
diamond(600, ty)
text(612, ty, 'signal in or out', 11.5, 400, MUTED)
o.append('</svg>')
open(out, 'w').write('\n'.join(o) + '\n')
