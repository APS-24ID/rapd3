import { type Type, provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { FakeHub, FakeStreams } from '../../testing/fakes';
import { dataset, event, group, project, sample, session } from '../../testing/fixtures';
import { HUB, OPEN_STREAM } from '../hub';
import { PACE } from '../live/follow';
import { ProjectPage, facts } from './project-page';
import { ProjectsPage } from './projects-page';
import { together } from './read';
import { inPucks } from './samples';
import { SessionPage } from './session-page';
import { SessionsPage } from './sessions-page';

async function open(page: Type<unknown>, hub: FakeHub, inputs: Record<string, string> = {}) {
  const streams = new FakeStreams();
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: streams.open },
      { provide: PACE, useValue: { gatherMs: 5, idleMs: 1e9 } },
    ],
  });
  const fixture = TestBed.createComponent(page);
  for (const [name, value] of Object.entries(inputs)) fixture.componentRef.setInput(name, value);
  await fixture.whenStable();
  const settle = async () => {
    await new Promise((done) => setTimeout(done, 20));
    await fixture.whenStable();
  };
  return { fixture, page: fixture.nativeElement as HTMLElement, streams, settle };
}

function filled(): FakeHub {
  const hub = new FakeHub();
  hub.groupsAre = [group()];
  hub.sessionsAre = [session()];
  hub.projectsAre = [project()];
  hub.samplesAre = [sample()];
  hub.rows.set('', {
    data: { datasets: [{ dataset: dataset({ sample_id: 'x1' }), jobs: [], known_structure: null }], next: 'older' },
    seq: 9,
  });
  return hub;
}

const cells = (page: HTMLElement, label: string) =>
  [...page.querySelectorAll(`[aria-label="${label}"] tbody tr`)].map((r) =>
    [...r.querySelectorAll('td')].map((c) => c.textContent?.trim()),
  );
const links = (page: HTMLElement, within: string) =>
  [...page.querySelectorAll(`${within} a`)].map((a) => a.getAttribute('href'));

describe('the lists of sessions and projects', () => {
  it('names each session’s group, and asks for each group once', async () => {
    const hub = filled();
    hub.sessionsAre.push(session({ session_id: 's0', session_number: null }));
    hub.nextIs = 's0';
    const { page } = await open(SessionsPage, hub);
    expect(cells(page, 'Sessions').map((r) => r.slice(0, 3))).toEqual([
      ['42', 'Example group', 'X'],
      ['no number', 'Example group', 'X'],
    ]);
    expect(hub.asked).toEqual(['sessions group= before=', 'group g1']);
    expect(links(page, '.pager')).toEqual(['/sessions?before=s0']);
  });

  it('keeps to one group from page to page', async () => {
    const hub = filled();
    hub.nextIs = 'p1';
    const { page } = await open(ProjectsPage, hub, { group_id: 'g1', before: 'p9' });
    expect(page.querySelector('h1')?.textContent).toBe('Projects of Example group');
    expect(hub.asked[0]).toBe('projects group=g1 before=p9');
    expect(links(page, '.pager')).toEqual(['/projects?group_id=g1', '/projects?group_id=g1&before=p1']);
  });

  it('shows a group it cannot read by its id', async () => {
    const hub = filled();
    hub.groupsAre = [];
    const { page } = await open(ProjectsPage, hub);
    expect(cells(page, 'Projects')[0].slice(0, 2)).toEqual(['Lysozyme', 'g1']);
  });

  it('reads again when a record changes', async () => {
    const hub = filled();
    const { page, streams, settle } = await open(ProjectsPage, hub);
    expect(streams.last.kinds).toContain('record.changed');
    hub.projectsAre = [project({ project_name: 'Renamed' })];
    streams.send(event(2, 'record.changed'));
    await settle();
    expect(cells(page, 'Projects')[0][0]).toBe('Renamed');
  });
});

describe('a session', () => {
  it('shows its datasets with their samples, and its samples with their projects', async () => {
    const { page, streams } = await open(SessionPage, filled(), { id: 's1', view: 'list' });
    expect(page.querySelector('h1')?.textContent).toContain('Session 42');
    expect(page.querySelector('[aria-label="Datasets"] .name')?.textContent).toContain('lyso-1');
    expect(cells(page, 'Samples')[0].slice(2, 4)).toEqual(['lyso-1', 'Lysozyme']);
    expect(links(page, '[aria-label="Samples"]')).toEqual(['/projects/p1']);
    expect(links(page, '.pager')).toEqual(['/sessions/s1?before=older&view=list']);
    // from the oldest of its reads: the records were read at 1, the datasets at 9
    expect(streams.last.after).toBe(1);
  });

  it('says that there is none, and shows nothing of the one before it', async () => {
    const hub = filled();
    const { fixture, page } = await open(SessionPage, hub, { id: 's1' });
    fixture.componentRef.setInput('id', 'gone');
    await fixture.whenStable();
    expect(page.querySelector('[role="alert"]')?.textContent).toContain('404: no session gone');
    expect(page.querySelector('h1')).toBeNull();
  });
});

describe('a project', () => {
  it('shows its files, samples and datasets', async () => {
    const hub = filled();
    hub.filesAre = [
      { project_id: 'p1', name: 'my model.pdb', kind: 'free_set', sha256: 'a', size: 2048, added: '2026-12-20T09:00:00+00:00', goes_with: 'm.pdb' },
    ];
    const { page } = await open(ProjectPage, hub, { id: 'p1' });
    expect(page.querySelector('h1')?.textContent).toContain('Lysozyme');
    expect(links(page, '[aria-label="Files"]')).toEqual(['/api/v1/projects/p1/files/my%20model.pdb']);
    expect(page.querySelector('.file')?.textContent).toContain('free set for m.pdb · 2.0 KB');
    expect(cells(page, 'Samples').length).toBe(1);
    expect(hub.asked).toContain('page before= of=p1');
  });

  it('says only what was given', () => {
    expect(facts(project())).toEqual([['Status', 'created']]);
    const cell = { a: 78, b: 78, c: 37, alpha: 90, beta: 90, gamma: 90 };
    expect(facts(project({ unit_cell: cell, project_priority: 0, processingToggle: false }))).toEqual([
      ['Status', 'created'],
      ['Priority', '0'],
      ['Unit cell', '78, 78, 37 Å; 90, 90, 90°'],
      ['Processing', 'switched off'],
    ]);
  });
});

it('puts samples in the order of their pucks, by number, and those in none last', () => {
  const at = (sample_name: string, puck_name: string | null, puck_pos: string | null) =>
    sample({ sample_name, puck_name, puck_pos });
  const given = [at('loose', null, null), at('b', 'P2', '1'), at('ten', 'P1', '10'), at('two', 'P1', '2')];
  expect(inPucks(given).map((s) => s.sample_name)).toEqual(['two', 'ten', 'b', 'loose']);
});

it('follows from the oldest of several reads', async () => {
  const read = (data: string, seq: number) => Promise.resolve({ data, seq });
  expect(await together(read('a', 7), read('b', 5))).toEqual({ data: ['a', 'b'], seq: 5 });
});
