"""Draw the figure on extending RAPD3 as SVG.

Usage: python3 make_extending_figure.py rapd3-extending.svg
Then:  rsvg-convert -z 2 -o rapd3-extending.png rapd3-extending.svg
"""
import sys

out = sys.argv[1]
W, H = 680, 1223
F = "font-family:'Helvetica Neue',Helvetica,Arial,sans-serif"
# fill, stroke, title colour, subtitle colour
R = {'purple': ('#EEEDFE', '#534AB7', '#3C3489', '#534AB7'),
     'teal': ('#E1F5EE', '#0F6E56', '#085041', '#0F6E56'),
     'amber': ('#FAEEDA', '#BA7517', '#633806', '#854F0B'),
     'gray': ('#F1EFE8', '#5F5E5A', '#444441', '#5F5E5A')}
INK, MUTED = '#2C2C2A', '#5F5E5A'
o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="{F}">',
     '<title>Extending RAPD3: where things plug in, xia2.multiplex, and later workflows</title>',
     f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>', '<defs>']
for k, col in [('job', '#534AB7'), ('add', '#0F6E56'), ('prop', '#BA7517')]:
    o.append(f'<marker id="a-{k}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M2 1L8 5L2 9" fill="none" stroke="{col}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker>')
o.append('</defs>')


def esc(t):
    return t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def text(x, y, t, size=12, fill=MUTED, weight=None, anchor=None):
    w = f' font-weight="{weight}"' if weight else ''
    a = f' text-anchor="{anchor}"' if anchor else ''
    o.append(f'<text x="{x}" y="{y}" dominant-baseline="central" font-size="{size}" fill="{fill}"{w}{a}>{esc(t)}</text>')


def box(c, x, y, w, h, title, sub=None, dashed=False, center=True):
    fill, stroke, tc, sc = R[c]
    d = ' stroke-dasharray="4 3"' if dashed else ''
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="0.75"{d}/>')
    tx, anc = (x + w / 2, 'middle') if center else (x + 12, None)
    if sub:
        text(tx, y + h / 2 - 9, title, 14, tc, 500, anc)
        text(tx, y + h / 2 + 9, sub, 12, sc, None, anc)
    else:
        text(tx, y + h / 2, title, 14, tc, 500, anc)


def arrow(d, kind='job', dash=None):
    col = {'job': '#534AB7', 'add': '#0F6E56', 'prop': '#BA7517'}[kind]
    da = f' stroke-dasharray="{dash}"' if dash else ''
    o.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.5"{da} marker-end="url(#a-{kind})"/>')


def heading(y, t):
    text(20, y, t, 15, INK, 600)


# 1. Where RAPD3 is extended
heading(26, '1. Where RAPD3 is extended')
text(20, 52, 'Fixed: a change needs a core release')
text(260, 52, 'Added as a folder or package, no core release')
fill, stroke, tc, sc = R['purple']
o.append(f'<rect x="20" y="64" width="220" height="252" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="0.75"/>')
text(34, 86, 'Core package', 14, tc, 500)
for i, line in enumerate(['Contract: six questions,', '  one summary shape each:',
                          '  characterise, reduce, assess,', '  combine, solve, fit-ligand',
                          'A record version on every kind', 'Hub: store, planner, queue',
                          'Worker and the shared runner', 'Web page: one view per question,',
                          '  plus generic display blocks']):
    text(34, 112 + i * 22, line, 12, sc)
ext = [('Wrapper', 'one per program; the only code that starts a program'),
       ('Pipeline', 'answers one of the six questions; found by entry point'),
       ('Planner rule', 'Python, found like a pipeline; proposes the next jobs'),
       ('Programs on a worker', 'the worker reports what it found; jobs go where it can run'),
       ('Site package', 'sender, records feed, publisher, copier (rapd3-necat)')]
for i, (t, s) in enumerate(ext):
    y = 64 + i * 52
    o.append(f'<line x1="240" y1="{y + 22}" x2="260" y2="{y + 22}" stroke="#B4B2A9" stroke-width="1"/>')
    box('teal', 260, y, 400, 44, t, s, center=False)

# 2. Worked example: xia2.multiplex
heading(350, '2. Worked example: xia2.multiplex on a dataset group')
text(20, 372, "Arrows are planner rules. Nothing in the core changes: combine's summary already holds clusters.")
box('gray', 20, 430, 120, 50, 'Run complete', 'in a named group')
box('purple', 165, 390, 150, 50, 'reduce: mxi', 'standard, on GPU')
box('teal', 165, 470, 150, 50, 'reduce: xia2', 'DIALS on the worker')
box('purple', 345, 390, 160, 50, 'combine-mxi', 'running summary')
box('teal', 345, 470, 160, 50, 'combine-multiplex', 'xia2.multiplex')
box('purple', 530, 390, 130, 50, 'Broadcast', 'events, web page')
box('gray', 530, 470, 130, 50, 'Pick a cluster', 'person or rule')
box('purple', 530, 552, 130, 50, 'solve, fit-ligand', 'on that merge')
arrow('M140 445 H152 V415 H163')
arrow('M140 465 H152 V495 H163', 'add')
arrow('M315 415 H343')
arrow('M315 495 H343', 'add')
arrow('M505 415 H528')
arrow('M505 495 H528', 'add')
arrow('M595 520 V550')
arrow('M240 440 V455 H425 V468', 'prop', '4 3')
text(432, 455, "or mxi's output, converted (P3)", 11, '#854F0B')
o.append('<path d="M425 520 V550" fill="none" stroke="#888780" stroke-width="1" stroke-dasharray="2 3"/>')
fill, stroke, tc, sc = R['gray']
o.append(f'<rect x="20" y="552" width="485" height="100" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="0.75"/>')
text(32, 570, 'What xia2.multiplex does with the members', 13, tc, 500)
for i, line in enumerate(['Filters unit cells against the median; cosym settles symmetry and the',
                          'indexing ambiguity; optional ΔCC½ rejection of datasets or image groups;',
                          'clusters by cell and by intensity, gated on completeness and multiplicity;',
                          'writes a merged MTZ per cluster, an HTML report and a JSON file.']):
    text(32, 590 + i * 16, line, 12, sc)
text(20, 672, 'Added: wrappers for xia2 (DIALS) and xia2.multiplex; the reduce-xia2 and combine-multiplex', 12, INK)
text(20, 690, 'pipelines; two planner rules. The dendrogram and per-cluster table travel as display blocks.', 12, INK)

# 3. Later workflows
heading(724, '3. Later workflows: what each one adds')
cols = [(320, 'New', 'wrapper'), (392, 'New', 'pipeline'), (464, 'Planner', 'rule'),
        (540, 'Programs', 'on a worker'), (618, 'Core', 'release')]
for x, a, b in cols:
    text(x, 746, a, 12, INK, 500, 'middle')
    text(x, 761, b, 12, INK, 500, 'middle')
Y, N, T = 'y', '-', 't'
rows = [('xia2.multiplex group merge', [Y, Y, T, Y, N]),
        ('Extra reductions: xia2, autoPROC, fast_dp', [Y, Y, Y, Y, N]),
        ('Best-dataset selection', [N, Y, Y, N, N]),
        ('Molecular replacement (Phaser)', [Y, Y, T, Y, N]),
        ('Fragment screen, each dataset', [N, N, Y, N, N]),
        ('Fragment campaign ranking', [Y, Y, T, Y, Y]),
        ('Experimental phasing, if ever', [Y, Y, Y, Y, Y]),
        ('Processing during collection', [N, Y, Y, N, Y])]
for i, (label, marks) in enumerate(rows):
    y = 786 + i * 28
    if i % 2 == 0:
        o.append(f'<rect x="16" y="{y - 14}" width="648" height="28" fill="#F7F6F2"/>')
    text(24, y, label, 12, INK)
    for (x, _, _), m in zip(cols, marks):
        core = x == 618
        col = '#D85A30' if core else '#0F6E56'
        if m == Y:
            o.append(f'<circle cx="{x}" cy="{y}" r="5.5" fill="{col}"/>')
        elif m == T:
            o.append(f'<circle cx="{x}" cy="{y}" r="5" fill="#FFFFFF" stroke="#BA7517" stroke-width="1.5"/>')
            o.append(f'<path d="M{x} {y - 5} A5 5 0 0 0 {x} {y + 5} Z" fill="#BA7517"/>')
        else:
            o.append(f'<line x1="{x - 5}" y1="{y}" x2="{x + 5}" y2="{y}" stroke="#B4B2A9" stroke-width="1.5"/>')
ly = 1020
o.append(f'<circle cx="26" cy="{ly}" r="5.5" fill="#0F6E56"/>')
text(37, ly, 'needed')
o.append(f'<circle cx="104" cy="{ly}" r="5" fill="#FFFFFF" stroke="#BA7517" stroke-width="1.5"/><path d="M104 {ly - 5} A5 5 0 0 0 104 {ly + 5} Z" fill="#BA7517"/>')
text(115, ly, 'needed, where the design is thin (P1, P2)')
o.append(f'<line x1="366" y1="{ly}" x2="376" y2="{ly}" stroke="#B4B2A9" stroke-width="1.5"/>')
text(384, ly, 'not needed')
o.append(f'<circle cx="474" cy="{ly}" r="5.5" fill="#D85A30"/>')
text(485, ly, 'a new question: core release')

# 4. Proposed decisions
heading(1054, '4. Decisions that make extending cheaper: P1 decided, P2 to P4 proposed')
props = [('P1  Planner rules as Python plugins', 'decided, ADR 0004; can wait for a group, retry'),
         ('P2  Limit group combines by free machines', 'one waits and takes new arrivals; several can run'),
         ('P3  One unmerged hand-over format', 'with converters, so multiplex takes mxi members'),
         ('P4  Questions as contract versions', 'a new question = a contract version + a view')]
for i, (t, s) in enumerate(props):
    x, y = 20 + (i % 2) * 325, 1070 + (i // 2) * 62
    box('amber', x, y, 315, 52, t, s, dashed=i > 0, center=False)

# Key
ky = 1205
for c, x, t in [('purple', 20, 'Core and phase 1'), ('teal', 170, 'Added, no core release'),
                ('amber', 350, 'Decision'), ('gray', 500, 'Input, person, note')]:
    fill, stroke, _, _ = R[c]
    o.append(f'<rect x="{x}" y="{ky - 7}" width="14" height="14" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="0.75"/>')
    text(x + 22, ky, t, 12, '#444441')
o.append('</svg>')
open(out, 'w', encoding='utf-8').write('\n'.join(o))
