import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { FakeHub, FakeStreams } from '../../testing/fakes';
import { asked, group, project, session } from '../../testing/fixtures';
import { type Draft, HubError, type Plan } from '../api/client';
import { routes } from '../app.routes';
import { HUB, OPEN_STREAM } from '../hub';
import { EMPTY, said } from './draft';
import { ANSWER, CHECK_AFTER } from './editor';

function filled(): FakeHub {
  const hub = new FakeHub();
  hub.groupsAre = [group()];
  hub.sessionsAre = [session()];
  hub.projectsAre = [project()];
  hub.nowIs.draft.projects = [{ id: 'p1', values: { project_name: 'lysozyme' }, take: {} }];
  hub.nowIs.draft.pucks = [
    {
      name: 'P1',
      keep: [],
      samples: [
        { id: 'x1', position: 1, values: { sample_name: 'a', project_name: 'lysozyme' }, take: {} },
        { id: 'x2', position: 2, values: { sample_name: 'b', project_name: 'lysozyme' }, take: {} },
      ],
    },
  ];
  return hub;
}

/** A plan that makes a sample of each named row without an id. */
const making = (draft: Draft): Partial<Plan> => ({
  items: draft.pucks.flatMap((p, i) =>
    p.samples.flatMap((r, k) =>
      said(r.values['sample_name']) && !r.id
        ? [{ where: `pucks/${i}/${k}`, kind: 'sample' as const, id: null, name: said(r.values['sample_name']), action: 'create' as const, changes: {} }]
        : [],
    ),
  ),
  pucks: draft.pucks.map((p, i) => ({ where: `pucks/${i}`, name: said(p.name), filling: 'new', suggested: 'new', present: 0, with_data: 0 })),
});

async function open(hub: FakeHub, url: string) {
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter(routes, withComponentInputBinding()),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: new FakeStreams().open },
      { provide: CHECK_AFTER, useValue: 1 },
      { provide: ANSWER, useValue: { everyMs: 1, times: 3 } },
    ],
  });
  const harness = await RouterTestingHarness.create(url);
  const settle = async () => {
    await new Promise((done) => setTimeout(done, 15));
    await harness.fixture.whenStable();
  };
  await settle();
  const page = () => harness.routeNativeElement as HTMLElement;
  const cell = (at: string) => page().querySelector<HTMLInputElement>(`[data-at="${at}"]`)!;
  const type = async (input: HTMLInputElement, text: string) => {
    input.focus();
    input.value = text;
    input.dispatchEvent(new Event('input'));
    await settle();
  };
  const press = async (name: string | RegExp) => {
    const all = [...page().querySelectorAll('button')];
    const found = all.find((b) => (typeof name === 'string' ? b.textContent?.trim() === name : name.test(b.textContent ?? '')));
    if (!found) throw new Error(`no button ${name}: ${all.map((b) => b.textContent?.trim())}`);
    found.click();
    await settle();
  };
  return { page, cell, type, press, settle, url: () => TestBed.inject(Router).url };
}

describe('a puck’s page', () => {
  it('shows 16 positions and sends no project it did not change', async () => {
    const hub = filled();
    const { page, cell } = await open(hub, '/groups/g1/pucks/P1');
    expect(page().querySelectorAll('.grid tbody tr')).toHaveLength(16);
    expect(cell('1-0').value).toBe('b');
    expect(hub.asked).toContain('now g1 P1');
    expect(hub.checked[0].projects).toEqual([]);
    expect(page().textContent).toContain('Nothing to save.');
  });

  it('checks what is typed, shows a problem in words and takes its suggestion', async () => {
    const hub = filled();
    hub.planOf = (d) =>
      said(d.pucks[0].samples[2].values['sample_name']) === 'c 1'
        ? { errors: 1, left_out: 1, problems: [{ level: 'error', where: 'pucks/0/2', field: 'sample_name', message: 'letters only: c_1?', suggest: 'c_1' }] }
        : {};
    const { page, cell, type, press } = await open(hub, '/groups/g1/pucks/P1');
    await type(cell('2-0'), 'c 1');
    expect(cell('2-0').getAttribute('aria-invalid')).toBe('true');
    expect(page().querySelector('.why')?.textContent).toContain('letters only');
    await press('Use c_1');
    expect(cell('2-0').value).toBe('c_1');
    expect(page().querySelector('.why')).toBeNull();
  });

  it('goes between cells by keys, and undoes', async () => {
    const { cell, type, settle } = await open(filled(), '/groups/g1/pucks/P1');
    const key = async (from: HTMLElement, k: KeyboardEventInit) => {
      from.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...k }));
      await settle();
    };
    cell('0-0').focus();
    await key(cell('0-0'), { key: 'Enter' });
    expect(document.activeElement).toBe(cell('1-0'));
    await type(cell('1-0'), 'z');
    await type(cell('1-0'), 'zz');
    await key(cell('1-0'), { key: 'z', ctrlKey: true });
    expect(cell('1-0').value).toBe('b'); // what was typed in one cell is one step
    await key(cell('1-0'), { key: 'ArrowUp', altKey: true });
    expect([cell('0-0').value, cell('1-0').value]).toEqual(['b', 'a']);
  });

  it('takes cells pasted from Excel', async () => {
    const { page, cell, settle } = await open(filled(), '/groups/g1/pucks/P1');
    cell('3-0').focus();
    const e = Object.assign(new Event('paste', { bubbles: true, cancelable: true }), {
      clipboardData: { getData: () => 'd\tlysozyme\r\ne\tlysozyme\r\n' },
    });
    cell('3-0').dispatchEvent(e);
    await settle();
    expect(e.defaultPrevented).toBe(true);
    expect([cell('3-0').value, cell('4-0').value, cell('4-1').value]).toEqual(['d', 'e', 'lysozyme']);
    expect(page().textContent).toContain('4 of 16 positions filled');
  });

  it('does not let a value another system keeps be typed over', async () => {
    const hub = filled();
    hub.nowIs.kept = { x1: ['sample_name'] };
    hub.nowIs.keepers = { x1: 'home' };
    const { cell } = await open(hub, '/groups/g1/pucks/P1');
    expect([cell('0-0').readOnly, cell('0-0').title, cell('1-0').readOnly]).toEqual([true, 'kept by home', false]);
  });

  it('saves what was checked and goes to the new puck’s address', async () => {
    const hub = filled();
    hub.planOf = making;
    const { page, cell, type, press, url } = await open(hub, '/groups/g1/pucks/new?name=P9');
    await type(cell('0-0'), 'n1');
    hub.nowIs.draft.pucks.push({ name: 'P9', keep: [], samples: [{ id: 'x9', position: 1, values: { sample_name: 'n1' }, take: {} }] });
    await press('Save 1 record');
    expect(hub.saves).toHaveLength(1);
    expect(hub.saves[0].draft.pucks[0]).toMatchObject({ name: 'P9', filling: 'new' });
    expect(hub.saves[0].leaveOut).toBe(false);
    expect(url()).toBe('/groups/g1/pucks/P9');
    expect(page().textContent).toContain('Saved P9.');
    expect(cell('0-0').value).toBe('n1');
  });

  it('starts a puck from another without its samples’ ids', async () => {
    const hub = filled();
    await open(hub, '/groups/g1/pucks/new?from=P1');
    const [first] = hub.checked[0].pucks[0].samples;
    expect([first.id, said(first.values['sample_name'])]).toEqual([null, 'a']);
  });

  it('checks again, saving nothing, when rapd3 has changed since', async () => {
    const hub = filled();
    hub.planOf = making;
    hub.saveFails = new HubError(409, 'this is no longer what was checked');
    const { page, cell, type, press } = await open(hub, '/groups/g1/pucks/P1');
    await type(cell('5-0'), 'n1');
    const before = hub.checked.length;
    await press('Save 1 record');
    expect(hub.checked.length).toBe(before + 1);
    expect(page().querySelector('[role=alert]')?.textContent).toContain('Nothing was saved');
    expect(cell('5-0').value).toBe('n1');
  });

  it('asks before work is left', async () => {
    const { cell, type, url } = await open(filled(), '/groups/g1/pucks/P1');
    const asked = vi.spyOn(globalThis, 'confirm').mockReturnValue(false);
    await TestBed.inject(Router).navigateByUrl('/projects');
    expect(asked).not.toHaveBeenCalled();
    await TestBed.inject(Router).navigateByUrl('/groups/g1/pucks/P1');
    await new Promise((done) => setTimeout(done, 15));
    await type(cell('0-0'), 'changed');
    await TestBed.inject(Router).navigateByUrl('/projects');
    expect(asked).toHaveBeenCalledOnce();
    expect(url()).toBe('/groups/g1/pucks/P1');
    asked.mockRestore();
  });
});

describe('uploading a sheet', () => {
  const sheet: Draft = {
    ...EMPTY,
    version: '1.3',
    projects: [{ row: 3, values: { project_name: 'lysozyme' }, take: {} }],
    pucks: [
      { name: 'P2', tab: 'Puck1', keep: [], samples: [{ row: 2, position: 1, values: { sample_name: 'ok' }, take: {} }, { row: 3, position: 2, values: { sample_name: 'not ok' }, take: {} }] },
      { name: null, tab: 'Puck2', keep: [], samples: [] },
    ],
  };
  const wrong = (d: Draft): Partial<Plan> => {
    const bad = d.pucks[0]?.samples.findIndex((r) => said(r.values['sample_name']) === 'not ok') ?? -1;
    const plan = making({ ...d, pucks: d.pucks.map((p) => ({ ...p, samples: p.samples.map((r, k) => (k === bad ? { ...r, values: {} } : r)) })) });
    if (bad < 0) return plan;
    return { ...plan, errors: 1, left_out: 1, problems: [{ level: 'error', where: `pucks/0/${bad}`, field: 'sample_name', tab: 'Puck1', cell: 'C3', message: 'letters only' }] };
  };

  async function upload(hub: FakeHub) {
    const it = await open(hub, '/groups/g1/samples/upload');
    const chooser = it.page().querySelector<HTMLInputElement>('input[type=file]')!;
    const file = new File(['sheet'], 'plate.xlsx');
    Object.defineProperty(chooser, 'files', { value: [file] });
    chooser.dispatchEvent(new Event('change'));
    await it.settle();
    return it;
  }

  it('shows what it would do and goes to a problem’s cell', async () => {
    const hub = filled();
    hub.sheetIs = sheet;
    hub.planOf = wrong;
    const { page, cell, press } = await upload(hub);
    expect(page().textContent).toContain('Puck1!C3');
    expect([...page().querySelectorAll('[role=tab]')].map((t) => t.textContent?.trim())).toEqual(['Projects (1)', 'P2 · 1']);
    expect(hub.saves).toEqual([]);
    await press('Go to it');
    expect(document.activeElement).toBe(cell('1-0'));
  });

  it('keeps the sheet with what it saves, and what was left out to correct', async () => {
    const hub = filled();
    hub.sheetIs = sheet;
    hub.planOf = wrong;
    const { page, press, cell } = await upload(hub);
    await press(/leaving out 1/);
    expect(hub.saves[0]).toMatchObject({ leaveOut: true, file: { name: 'plate.xlsx', content: btoa('sheet') } });
    expect(page().textContent).toContain('Saved, leaving out 1');
    await press(/^P2/);
    expect(cell('1-0').value).toBe('not ok');
  });

  it('says why a file cannot be read', async () => {
    const { page } = await upload(filled());
    expect(page().querySelector('[role=alert]')?.textContent).toContain('this is not a sample sheet');
  });
});

describe('a project’s form', () => {
  it('changes one project and goes back to it', async () => {
    const hub = filled();
    hub.planOf = () => ({ items: [{ where: 'projects/0', kind: 'project', id: 'p1', name: 'lysozyme', action: 'change', changes: { ligand: [null, 'NAG'] } }] });
    const { page, type, press, url } = await open(hub, '/projects/p1/edit');
    await type(page().querySelector('[data-field=ligand]')!, 'nag');
    expect(page().textContent).toContain('Ligand');
    hub.rows.set('', { data: { datasets: [], next: null }, seq: 1 });
    await press('Save 1 record');
    expect(hub.saves[0].draft.projects).toMatchObject([{ id: 'p1', values: { ligand: 'nag' } }]);
    expect(url()).toBe('/projects/p1');
  });
});

describe('a group’s samples', () => {
  it('are shown by puck, with ways to add to them', async () => {
    const hub = filled();
    hub.nowIs.unplaced = [{ sample_id: 'x3', sample_name: 'loose', project_name: null, puck_name: null, puck_pos: null }];
    hub.uploadsAre = [{ upload_id: 'u1', at: '2026-12-20T15:00:00Z', by: {}, name: 'plate.xlsx', sha256: '', counts: { 'samples create': 1 } }];
    const { page } = await open(hub, '/groups/g1/samples');
    expect(page().querySelector('[aria-label="Puck P1"]')?.textContent).toContain('2 of 16');
    const links = [...page().querySelectorAll('a')].map((a) => a.getAttribute('href'));
    expect(links).toContain('/groups/g1/pucks/new');
    expect(links).toContain('/api/v1/groups/g1/sample-sheet/download');
    expect(page().textContent).toContain('loose');
    expect(page().textContent).toContain('1 sample new');
  });

  it('open at once for someone in one group', async () => {
    const hub = filled();
    hub.meIs = { sign_in: false, view_as: true, person: { sub: 'u', name: 'Ada Example', email: null, staff: false, groups: [{ group_id: 'g1', group_name: 'Example group', admin: false }] } };
    const { url } = await open(hub, '/samples');
    expect(url()).toBe('/groups/g1/samples');
  });
});

describe('samples that live in another system', () => {
  const home = (hub: FakeHub, waiting = 0) => {
    hub.planOf = (draft) => ({ ...making(draft), system: 'Example home', waiting });
    hub.asksHome = 1;
    return hub;
  };

  it('waits for it, and says it is saved once it is done', async () => {
    const hub = home(filled());
    const { cell, type, press, page } = await open(hub, '/groups/g1/pucks/P1');
    await type(cell('2-0'), 'c');
    await press(/Save 1/);
    expect(page().textContent).toContain('Saved P1.');
  });

  it('goes to the group’s samples when it does not answer', async () => {
    const hub = home(filled());
    hub.nowIs.waiting = 1;
    const { cell, type, press } = await open(hub, '/groups/g1/pucks/P1');
    await type(cell('2-0'), 'c');
    await press(/Save 1/);
    expect(TestBed.inject(Router).url).toBe('/groups/g1/samples');
  });

  it('keeps a project as typed when it is refused, and says why', async () => {
    const hub = home(filled());
    hub.planOf = () => ({
      system: 'Example home',
      items: [{ where: 'projects/0', kind: 'project', id: 'p1', name: 'lysozyme', action: 'change', changes: {} }],
    });
    const save = hub.saveDraft.bind(hub);
    hub.saveDraft = (id, s) => {
      hub.requestsAre = [asked({ record: 'project', action: 'change', name: 'lysozyme', fields: ['ligand'], state: 'refused', reason: 'no such ligand' })];
      return save(id, s);
    };
    const { page, type, press } = await open(hub, '/projects/p1/edit');
    const ligand = () => page().querySelector<HTMLInputElement>('[data-field="ligand"]')!;
    await type(ligand(), 'QQQ');
    await press(/Save 1/);
    expect(page().textContent).toContain('Example home refused to change the project lysozyme: ligand: no such ligand.');
    expect(ligand().value).toBe('QQQ');
  });

  it('saves nothing more while earlier changes wait', async () => {
    const hub = home(filled(), 2);
    const { cell, type, page } = await open(hub, '/groups/g1/pucks/P1');
    await type(cell('2-0'), 'c');
    expect(page().textContent).toContain('2 earlier changes wait for Example home');
    const save = [...page().querySelectorAll('button')].find((b) => /^\s*Save/.test(b.textContent ?? ''))!;
    expect(save.disabled).toBe(true);
  });
});
