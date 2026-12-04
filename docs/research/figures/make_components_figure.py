"""Draw the phase 1 components figure as SVG.

Usage: python3 make_components_figure.py rapd3-phase1-components.svg
Then:  rsvg-convert -z 2 -o rapd3-phase1-components.png rapd3-phase1-components.svg
"""
import sys
out=sys.argv[1]
R={'purple':('#EEEDFE','#534AB7','#3C3489','#534AB7'),
   'teal':('#E1F5EE','#0F6E56','#085041','#0F6E56'),
   'gray':('#F1EFE8','#5F5E5A','#444441','#5F5E5A')}
boxes=[('gray',40,30,135,'NE-CAT Redis','beamline streams'),
('gray',195,30,135,'Authenticator',"remote's records"),
('gray',350,30,135,'Authenticator','OIDC sign-in'),
('gray',505,30,135,'People, agents','web, CLI, MCP'),
('teal',40,120,135,'NE-CAT sender','data ready'),
('teal',195,120,135,'NE-CAT adapter','feeds records'),
('purple',350,120,290,'Hub','SQLite store, planner, event log'),
('purple',40,210,600,'RAPD3 Redis','streams: signals, records, jobs, worker events, events'),
('teal',40,310,135,'Publisher','reshapes events'),
('teal',195,310,135,'Copier','results to users'),
('purple',350,310,290,'Worker pool','mxi on GPU, DIMPLE on CCP4'),
('gray',40,410,135,'NE-CAT systems','remote, collection'),
('gray',195,410,135,"Users' dirs",'copy + SHA1SUMS'),
('gray',350,410,120,'Image files','read in place'),
('purple',490,410,150,'Shared record','MongoDB, read-only')]
C={'redis':('#D85A30',''),'http':('#378ADD',''),'oidc':('#BA7517','6 4'),'mongo':('#639922',''),'file':('#888780','3 3')}
lines=[('redis','M107 80 V118',0),('redis','M107 170 V208',0),('redis','M262 170 V208',0),('redis','M495 172 V208',1),
('redis','M107 260 V308',0),('redis','M262 260 V308',0),('redis','M495 262 V308',1),('redis','M107 360 V408',0),
('mongo','M262 80 V118',0),('http','M572 80 V118',1),('http','M640 335 H654 V160 H642',0),
('http','M380 170 V190 H20 V287 H300 V308',0),
('oidc','M417 80 V118',0),
('mongo','M640 130 H668 V435 H642',0),('mongo','M565 460 V485 H140 V462',0),
('file','M410 410 V362',0),('file','M262 360 V408',0)]
F="font-family:'Helvetica Neue',Helvetica,Arial,sans-serif"
o=[f'<svg xmlns="http://www.w3.org/2000/svg" width="680" height="575" viewBox="0 0 680 575" style="{F}">',
'<title>RAPD3 phase 1 components at NE-CAT</title>','<rect width="680" height="575" fill="#FFFFFF"/>','<defs>']
for k,(col,_) in C.items():
    o.append(f'<marker id="a-{k}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M2 1L8 5L2 9" fill="none" stroke="{col}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker>')
o.append('</defs>')
o.append('<path d="M10 104 H676 V475 H478 V382 H10 Z" fill="#FDF6E9" stroke="#E5C98F" stroke-width="1" stroke-linejoin="round"/>')
o.append('<text x="18" y="114" dominant-baseline="central" font-size="12" font-weight="500" fill="#854F0B">RAPD3</text>')
for c,x,y,w,t,sub in boxes:
    fill,stroke,tc,sc=R[c]; cx=x+w/2
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="50" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="0.75"/>')
    o.append(f'<text x="{cx}" y="{y+17}" text-anchor="middle" dominant-baseline="central" font-size="14" font-weight="500" fill="{tc}">{t.replace("&","&amp;")}</text>')
    o.append(f'<text x="{cx}" y="{y+35}" text-anchor="middle" dominant-baseline="central" font-size="12" fill="{sc}">{sub}</text>')
for k,d,both in lines:
    col,dash=C[k]
    da=f' stroke-dasharray="{dash}"' if dash else ''
    ms=f' marker-start="url(#a-{k})"' if both else ''
    o.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.5"{da}{ms} marker-end="url(#a-{k})"/>')
for x,y,t in [(270,99,'change streams'),(580,99,'SSE'),(308,300,'HTTP: result files')]:
    o.append(f'<text x="{x}" y="{y}" font-size="12" fill="#5F5E5A">{t}</text>')
leg=[('redis',40,'Redis stream'),('http',170,'HTTP'),('oidc',250,'OIDC sign-in'),('mongo',380,'MongoDB'),('file',480,'File access')]
for k,x,t in leg:
    col,dash=C[k]; da=f' stroke-dasharray="{dash}"' if dash else ''
    o.append(f'<line x1="{x}" y1="518" x2="{x+24}" y2="518" stroke="{col}" stroke-width="2"{da}/><text x="{x+30}" y="518" dominant-baseline="central" font-size="12" fill="#444441">{t}</text>')
o.append('<rect x="440" y="538" width="14" height="14" rx="3" fill="#FDF6E9" stroke="#E5C98F" stroke-width="0.75"/><text x="462" y="545" dominant-baseline="central" font-size="12" fill="#444441">Inside RAPD3</text>')
for c,x,t in [('purple',40,'RAPD3 core'),('teal',170,'rapd3-necat'),('gray',300,'Outside RAPD3')]:
    fill,stroke,_,_=R[c]
    o.append(f'<rect x="{x}" y="538" width="14" height="14" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="0.75"/><text x="{x+22}" y="545" dominant-baseline="central" font-size="12" fill="#444441">{t}</text>')
o.append('</svg>')
open(out,'w').write('\n'.join(o))
