import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { Collection, Crystal, Picture, Timeline } from '../api/client';
import { HUB, OPEN_STREAM } from '../hub';
import { PACE } from '../live/follow';
import { SessionPage } from '../people/session-page';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import { group, job, processing, session } from '../../testing/fixtures';
import { DatasetPictures } from './dataset-pictures';
import { beamAt, lasting, picturesOf, scaleBar, stoodAt, stops, typeOf, visit } from './timeline-data';

function picture(over: Partial<Picture> = {}): Picture {
  return {
    picture_id: 'p1',
    point: null,
    taken_at: '2026-12-24T10:00:00Z',
    width: 918,
    height: 768,
    omega: 223,
    kappa: null,
    phi: null,
    zoom: 1,
    um_per_px: [2.5, 2.5],
    beam_px: [459, 384],
    ...over,
  };
}
function collection(id: string, over: Partial<Collection> = {}): Collection {
  return { id, at: '2026-12-24T10:00:00Z', point: null, type: 'run', action: 'run', recorded: true, processing: null, pictures: [], ...over } as Collection;
}
function crystal(id: string, over: Partial<Crystal> = {}): Crystal {
  return {
    id,
    beamline: 'X',
    mount_seq: 1,
    sample_id: null,
    sample_name: `s-${id}`,
    crystal: null,
    puck_name: null,
    puck_pos: null,
    start: '2026-12-24T10:00:00Z',
    end: '2026-12-24T10:10:00Z',
    count: 1,
    types: { run: 1 },
    collections: [collection(`${id}-1`)],
    ...over,
  };
}

/** Two crystals with their collections, and an older one without. */
function made(): Timeline {
  const taken = processing([job({ state: 'running' })], { dataset_id: 'd1' });
  return {
    session_id: 's1',
    crystals: [
      crystal('new', {
        mount_seq: 9,
        puck_name: 'P1',
        puck_pos: '4',
        start: '2026-12-24T14:00:00Z',
        end: '2026-12-24T14:10:00Z',
        count: 3,
        types: { run: 1, multipoint: 1, raster: 1 },
        collections: [
          collection('n1', { processing: taken, pictures: [picture()] }),
          collection('n2', { type: 'raster', action: 'raster', recorded: false, pictures: [picture({ picture_id: 'p2', taken_at: '2026-12-24T14:05:00Z' })] }),
          collection('n3', { type: 'multipoint', action: 'run_multipoint', point: 1 }),
        ],
      }),
      crystal('mid'),
      crystal('old', { collections: null, start: '2026-12-23T10:00:00Z', end: '2026-12-23T10:10:00Z' }),
    ],
  };
}

async function open(timeline: Timeline) {
  const hub = new FakeHub();
  hub.groupsAre = [group()];
  hub.sessionsAre = [session()];
  hub.timelineIs = timeline;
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
  const fixture = TestBed.createComponent(SessionPage);
  document.body.append(fixture.nativeElement);
  fixture.componentRef.setInput('id', 's1');
  await fixture.whenStable();
  const settle = async () => {
    await new Promise((done) => setTimeout(done, 20));
    await fixture.whenStable();
  };
  return { hub, streams, settle, page: fixture.nativeElement as HTMLElement };
}

describe('what is drawn on a picture', () => {
  it('gives a round length for the scale bar, as a share of the picture', () => {
    // 918 pixels of 2.5 µm are 2295 µm across
    expect(scaleBar(picture())).toEqual({ label: '500 µm', percent: (100 * 500) / 2295 });
    expect(scaleBar(picture({ um_per_px: [0.5, 0.5] }))?.label).toBe('100 µm');
    expect(scaleBar(picture({ um_per_px: [10, 10] }))?.label).toBe('2 mm');
    expect(scaleBar(picture({ um_per_px: null }))).toBeNull();
  });

  it('puts the beam where it goes through, unless that is off the picture', () => {
    expect(beamAt(picture())).toEqual({ left: 50, top: 50 });
    expect(beamAt(picture({ beam_px: [0, 768] }))).toEqual({ left: 0, top: 100 });
    expect(beamAt(picture({ beam_px: [1000, 5] }))).toBeNull();
    expect(beamAt(picture({ beam_px: null }))).toBeNull();
  });

  it('says only the angles that were given', () => {
    expect(stoodAt(picture({ omega: 223.004, kappa: 0 }))).toBe('ω 223° · κ 0° · zoom 1');
    expect(stoodAt(picture({ omega: null, zoom: null }))).toBe('');
  });
});

describe('the order of a timeline', () => {
  it('marks days and long pauses, among the crystals read with their collections', () => {
    const got = stops(made().crystals).map((s) => (s.kind === 'crystal' ? s.id : s.kind));
    expect(got).toEqual(['day', 'new', 'gap', 'mid', 'gap']);
    const gap = stops(made().crystals).find((s) => s.kind === 'gap');
    expect(gap).toMatchObject({ text: '3 h 50 min with no collection started' });
  });

  it('gives lengths of time shortly', () => {
    expect([20, 90 * 60, 26 * 3600 + 300].map(lasting)).toEqual(['under a minute', '1 h 30 min', '1 d 2 h']);
  });

  it('orders pictures by when they were taken, and points taken together by their number', () => {
    const of = (id: string, point: number) => picture({ picture_id: id, point });
    const c = crystal('c', { collections: [collection('b', { pictures: [of('b', 1)] }), collection('a', { pictures: [of('a', 0)] })] });
    expect(picturesOf([c]).map((s) => s.picture.picture_id)).toEqual(['a', 'b']);
  });

  it('draws a visit of any length with few marks, and one of a moment', () => {
    const at = (h: number) => new Date(Date.parse('2026-12-01T00:00:00Z') + h * 3_600_000).toISOString();
    for (const hours of [0, 1, 7, 30, 24 * 9, 24 * 400]) {
      const { bars, ticks } = visit([crystal('b', { start: at(hours), end: at(hours) }), crystal('a', { start: at(0), end: at(0) })]);
      expect(bars.map((b) => b.crystal.id)).toEqual(['a', 'b']);
      expect(bars.every((b) => b.left >= 0 && b.left <= 100)).toBe(true);
      expect(ticks.length).toBeLessThanOrEqual(8);
    }
    expect(visit([])).toEqual({ bars: [], ticks: [] });
  });
});

describe('a session’s timeline', () => {
  it('opens on it, newest crystal first, with each one’s collections', async () => {
    const { hub, page } = await open(made());
    expect(hub.asked).toContain('timeline s1 most=15');
    expect([...page.querySelectorAll('h3')].map((h) => h.textContent)).toEqual(['s-new', 's-mid']);
    expect(page.querySelector('.crystal .hd')?.textContent).toContain('mount 9 · puck P1, position 4');
    const [run, raster, point] = page.querySelectorAll('.crystal li');
    expect(run.querySelector('a')?.getAttribute('href')).toBe('/datasets/d1');
    expect(run.querySelector('button')?.getAttribute('aria-label')).toContain('Enlarge the picture of s-new before');
    expect(run.querySelector('button')?.getAttribute('aria-label')).toContain('ω 223°');
    expect(run.querySelector('img')?.getAttribute('src')).toBe('/api/v1/pictures/p1/file');
    expect(run.querySelector('img')?.getAttribute('loading')).toBe('lazy');
    expect(raster.textContent).toContain('rapd3 does not process this kind');
    expect(point.textContent).toContain('no picture');
    expect(point.querySelector('.type')?.textContent).toBe('multipoint · point 2');
    expect(page.querySelector('[aria-current="page"]')?.textContent).toBe('Timeline');
  });

  it('gives each type its colour, the same in the rows and on the strip, with its name', async () => {
    const { page } = await open(made());
    const rows = [...page.querySelectorAll<HTMLElement>('.crystal li')];
    expect(rows.map((r) => r.style.getPropertyValue('--type'))).toEqual(
      ['run', 'raster', 'multipoint', 'run'].map((t) => `var(--t-${t})`),
    );
    const newest = [...page.querySelectorAll('r-visit-strip button')].at(-1)!;
    const parts = [...newest.querySelectorAll<HTMLElement>('span')];
    expect(parts.map((s) => s.style.background)).toEqual(
      ['run', 'multipoint', 'raster'].map((t) => `var(--t-${t})`),
    );
    expect(newest.getAttribute('aria-label')).toContain('3 collections: 1 run, 1 multipoint, 1 raster');
    // The key counts the whole visit, with the crystal not yet read with its collections
    const key = [...page.querySelectorAll('r-visit-strip .key li')].map((l) => l.textContent?.trim());
    expect(key).toEqual(['run 3', 'multipoint 1', 'raster 1']);
  });

  it('calls a type rapd3 does not know by the beamline’s word for it', () => {
    expect(typeOf(collection('a', { type: 'other', action: 'grid_dance' }))).toBe('grid dance');
    expect(typeOf(collection('a', { type: 'other', action: null }))).toBe('type not known');
  });

  it('reads again when a picture arrives', async () => {
    const { hub, page, streams, settle } = await open(made());
    const next = made();
    next.crystals[1].collections![0].pictures = [picture({ picture_id: 'late' })];
    hub.timelineIs = next;
    expect(streams.last.kinds).toContain('picture.added');
    streams.last.onEvent({ seq: 2, at: '2026-12-24T14:06:00Z', kind: 'picture.added' } as never);
    await settle();
    expect(page.querySelectorAll('.crystal img').length).toBe(3);
  });

  it('asks for earlier crystals, by the button or by the strip', async () => {
    const { hub, page, settle } = await open(made());
    const button = [...page.querySelectorAll('button')].find((b) => b.textContent?.includes('earlier'));
    expect(button?.textContent).toContain('1 more');
    const bars = page.querySelectorAll<HTMLButtonElement>('r-visit-strip button');
    expect(bars.length).toBe(3);
    const all = made();
    all.crystals[2].collections = [collection('o1')];
    hub.timelineIs = all;
    bars[0].click(); // the oldest
    await settle();
    expect(hub.asked).toContain('timeline s1 most=17');
    expect(document.activeElement?.textContent).toBe('s-old');
  });

  it('is one stop for the tab key on the strip, moved along by the arrows', async () => {
    const { page, settle } = await open(made());
    const bars = [...page.querySelectorAll<HTMLButtonElement>('r-visit-strip button')];
    expect(bars.map((b) => b.tabIndex)).toEqual([-1, -1, 0]);
    bars[2].focus();
    bars[2].dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }));
    await settle();
    expect(document.activeElement).toBe(bars[1]);
    expect(bars.map((b) => b.tabIndex)).toEqual([-1, 0, -1]);
  });

  it('enlarges a picture, and goes from it to the others', async () => {
    const { page, settle } = await open(made());
    const box = page.querySelector('dialog')!;
    // Not every test browser has it
    box.showModal ??= () => box.setAttribute('open', '');
    page.querySelector<HTMLButtonElement>('.crystal li button')!.click();
    await settle();
    expect(box.querySelector('img')?.getAttribute('src')).toContain('/p1/');
    expect(box.querySelector('img')?.alt).toContain('s-new');
    box.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    await settle();
    expect(box.querySelector('img')?.getAttribute('src')).toContain('/p2/');
    expect(box.textContent).toContain('2 of 2');
  });

  it('says that a picture could not be read, and that nothing was collected', async () => {
    const { page, settle } = await open(made());
    page.querySelector('.crystal img')!.dispatchEvent(new Event('error'));
    await settle();
    expect(page.querySelector('.crystal li')?.textContent).toContain('could not be read');
    TestBed.resetTestingModule();
    const none = await open({ session_id: 's1', crystals: [] });
    expect(none.page.textContent).toContain('Nothing collected yet');
  });
});

describe('a dataset’s pictures', () => {
  async function shown(hub: FakeHub) {
    TestBed.configureTestingModule({
      providers: [provideZonelessChangeDetection(), provideRouter([]), { provide: HUB, useValue: hub }],
    });
    const fixture = TestBed.createComponent(DatasetPictures);
    fixture.componentRef.setInput('datasetId', 'd1');
    await fixture.whenStable();
    await new Promise((done) => setTimeout(done));
    await fixture.whenStable();
    return fixture.nativeElement as HTMLElement;
  }

  it('shows them where there are any', async () => {
    const hub = new FakeHub();
    hub.picturesAre = [picture()];
    expect((await shown(hub)).querySelectorAll('img').length).toBe(1);
  });

  it('shows nothing where there are none, or they cannot be read', async () => {
    expect((await shown(new FakeHub())).textContent?.trim()).toBe('');
    TestBed.resetTestingModule();
    const hub = new FakeHub();
    hub.datasetPictures = () => Promise.reject(new Error('away'));
    expect((await shown(hub)).textContent?.trim()).toBe('');
  });
});
