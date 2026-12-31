import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import type { ProcessingJob, ResultDocument } from '../api/client';
import { FakeHub, FakeStreams } from '../../testing/fakes';
import {
  DATASET_ID,
  FIT_ID,
  PICTURE_ID,
  RESULT_ID,
  eventAt,
  fitSummary,
  job,
  pictureDocument,
  pictureJob,
  processing,
  reduceSummary,
  resultContext,
  resultDocument,
} from '../../testing/fixtures';
import { HUB, OPEN_STREAM } from '../hub';
import { column } from './blocks';
import { pictureJobOf } from './fit-pictures';
import { labelAt } from './marked-picture';
import type { Reduce1 } from './reduce1';
import { shellFigures } from './reduce-view';
import { ResultPage } from './result-page';

const REPORT = '<!doctype html><html><body><script>parent.document</script></body></html>';
const file = (role: string, name: string, label: string | null = null) => ({
  role, label, name, sha256: '1'.repeat(64), size: 10, format: 'x', where: { kind: 'storage' },
});

function fit(over: Partial<ResultDocument> = {}): ResultDocument {
  return resultDocument({
    job_id: FIT_ID,
    question: 'fit-ligand',
    summary_version: 'fit-ligand/1',
    summary: fitSummary(),
    blocks: [{ type: 'viewer3d', title: 'Model and maps', version: 1 }],
    files: [file('model', 'final.mmcif')] as ResultDocument['files'],
    provenance: { execution: { pipeline: 'dimple-refine' } },
    ...over,
  });
}

async function open(document: ResultDocument, jobs: ProcessingJob[] = [], ready?: (hub: FakeHub) => void) {
  const hub = new FakeHub();
  const streams = new FakeStreams();
  hub.results.set(document.result_id, { document, context: resultContext({ job: job({ job_id: document.job_id }) }) });
  hub.reads = [{ data: processing(jobs), seq: 7 }];
  ready?.(hub);
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter([]),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: streams.open },
    ],
  });
  const fixture = TestBed.createComponent(ResultPage);
  fixture.componentRef.setInput('id', document.result_id);
  await fixture.whenStable();
  const page = fixture.nativeElement as HTMLElement;
  const part = (name: string) => page.querySelector(`section[aria-label="${name}"]`) as HTMLElement;
  return { hub, streams, page, part, settle: () => fixture.whenStable() };
}

describe('a fit’s model in its maps', () => {
  const both = [file('model', 'final.mmcif'), file('map_coefficients', 'final.mtz')] as ResultDocument['files'];
  const say = (frame: HTMLIFrameElement, data: unknown, source: unknown = frame.contentWindow) =>
    window.dispatchEvent(new MessageEvent('message', { data, origin: location.origin, source: source as Window }));

  afterEach(() => vi.unstubAllGlobals());

  it('gives the viewer both files and the sites, once it is ready', async () => {
    const asked: string[] = [];
    vi.stubGlobal('fetch', async (url: string) => (asked.push(url), new Response(url)));
    const { part, settle } = await open(fit({ files: both }));
    const frame = part('The model in its maps').querySelector('iframe')!;
    expect(frame.getAttribute('src')).toBe('viewer/index.html');
    const given = vi.spyOn(frame.contentWindow!, 'postMessage').mockImplementation(() => {});
    say(frame, { ready: true }, window); // not from the viewer
    await settle();
    expect(given).not.toHaveBeenCalled();
    say(frame, { ready: true });
    await settle();
    expect(asked.map((u) => u.split('/').at(-1))).toEqual(['final.mmcif', 'final.mtz']);
    const [shown] = given.mock.calls[0] as unknown as [{ name: string; sites: { label: string; at: number[] }[] }];
    expect(shown.name).toBe('final.mmcif');
    expect(shown.sites[0]).toEqual({ label: 'Site 1', at: (fitSummary()['blobs'] as { position: number[] }[])[0].position });
  });

  it('says so when it cannot be drawn', async () => {
    const { part, settle } = await open(fit({ files: both }));
    say(part('The model in its maps').querySelector('iframe')!, { problem: 'no WebGL' });
    await settle();
    expect(part('The model in its maps').querySelector('[role="alert"]')?.textContent).toContain('no WebGL');
  });

  it('is left to the program’s own report where there is one', async () => {
    const files = [...both, file('report', 'report.html')] as ResultDocument['files'];
    const { page } = await open(fit({ files }), [], (h) => h.texts.set('report.html', REPORT));
    expect(page.querySelectorAll('section[aria-label="The model in its maps"]').length).toBe(1);
    expect(page.querySelector('r-maps')).toBeNull();
  });
});

describe('a program’s own report in the page', () => {
  const withReport = () => fit({ files: [file('model', 'final.mmcif'), file('report', 'report.html')] as ResultDocument['files'] });

  it('runs its scripts in a frame that can never act as the signed-in person', async () => {
    const { hub, part } = await open(withReport(), [], (h) => h.texts.set('report.html', REPORT));
    const frame = part('The model in its maps').querySelector('iframe') as HTMLIFrameElement;
    expect(frame.getAttribute('sandbox')).not.toContain('allow-same-origin');
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts allow-forms');
    expect(frame.hasAttribute('src')).toBe(false);
    expect(frame.getAttribute('srcdoc')).toBe(REPORT);
    expect(frame.getAttribute('allow')).toBe('fullscreen');
    expect(hub.asked).toContain(`text ${RESULT_ID} report.html`);
  });

  it('takes the place of the note that the page draws no model', async () => {
    const { page } = await open(withReport(), [], (h) => h.texts.set('report.html', REPORT));
    expect(page.textContent).not.toContain('does not draw the model');
    TestBed.resetTestingModule();
    expect((await open(fit())).page.textContent).toContain('does not draw the model');
  });

  it('says plainly when it cannot be loaded', async () => {
    const { part } = await open(withReport());
    const said = part('The model in its maps');
    expect(said.querySelector('[role=alert]')?.textContent).toContain('could not be loaded: 404: no file report.html');
    expect(said.querySelector('iframe')).toBeNull();
  });
});

describe('image blocks', () => {
  it('show the file with their role, or their label among the others, side by side', async () => {
    const image = (title: string, role: string, label: string | null, caption: string | null) => ({
      type: 'image', version: 1, title, role, label, caption,
    });
    const { page } = await open(
      resultDocument({
        blocks: [
          image('First', 'other', 'view 1', 'From the front'),
          image('Second', 'other', 'view 2', null),
          image('Gone', 'other', 'view 3', null),
        ],
        files: [file('other', 'b.png', 'view 2'), file('other', 'a.png', 'view 1')] as ResultDocument['files'],
      }),
    );
    const shots = [...page.querySelectorAll('.shots figure')];
    expect(shots.map((s) => s.querySelector('img')?.getAttribute('src') ?? null)).toEqual([
      `/api/v1/results/${RESULT_ID}/files/a.png`,
      `/api/v1/results/${RESULT_ID}/files/b.png`,
      null,
    ]);
    expect(shots[0].querySelector('figcaption')?.textContent?.trim()).toBe('First: From the front');
    expect(shots[0].querySelector('img')?.alt).toBe('From the front');
    expect(shots[1].querySelector('img')?.alt).toBe('Second');
    expect(shots[2].textContent).toContain('could not be read');
  });
});

describe('the pictures of a fit', () => {
  it('come from the job that took the fit’s result', async () => {
    const { part } = await open(fit(), [job(), pictureJob({ state: 'succeeded', result_id: PICTURE_ID })], (h) =>
      h.results.set(PICTURE_ID, { document: pictureDocument({ not_drawn: 1 }), context: resultContext() }),
    );
    const shown = part('DIMPLE’s pictures');
    expect([...shown.querySelectorAll('img')].map((i) => i.getAttribute('src'))).toEqual([
      `/api/v1/results/${PICTURE_ID}/files/one.png`,
      `/api/v1/results/${PICTURE_ID}/files/two.png`,
    ]);
    expect(shown.textContent).toContain('1 more could not be drawn.');
  });

  it('are waited for while they are drawn, and shown when they are ready', async () => {
    const { hub, part, streams, settle } = await open(fit(), [pictureJob({ state: 'running' })]);
    expect(part('DIMPLE’s pictures').textContent).toContain('being drawn');
    expect(streams.last).toMatchObject({ after: 7, datasetId: DATASET_ID });
    hub.results.set(PICTURE_ID, { document: pictureDocument(), context: resultContext() });
    hub.reads = [{ data: processing([pictureJob({ state: 'succeeded', result_id: PICTURE_ID })]), seq: 9 }];
    streams.send({ ...eventAt(9, 'job.finished', '2026-12-20T11:00:00Z'), job_id: pictureJob().job_id });
    await settle();
    expect(part('DIMPLE’s pictures').querySelectorAll('img').length).toBe(2);
    expect(part('DIMPLE’s pictures').textContent).not.toContain('could not be drawn');
    expect(streams.last.closed).toBe(true);
  });

  it('are not spoken of when no job draws them', async () => {
    const other = pictureJob({ inputs: [{ kind: 'result', job_id: 'another' }] });
    const { page } = await open(fit(), [job(), other]);
    expect(page.textContent).not.toContain('pictures');
    expect(pictureJobOf([other, pictureJob({ state: 'cancelled' })], FIT_ID)).toBeNull();
  });

  it('are shown by their own result’s page alone', async () => {
    const { page } = await open(pictureDocument({ not_drawn: 2 }));
    expect(page.querySelector('h1')?.textContent).toBe('Pictures of the fit');
    expect(page.querySelectorAll('.shots img').length).toBe(2);
    expect(page.textContent).toContain('2 more could not be drawn.');
    expect(page.textContent).not.toContain('no view of');
  });
});

describe('a reduction’s plots by resolution', () => {
  it('lead with CC½ and completeness on one axis in 1/d², labelled in Å', () => {
    const [cc, strong] = shellFigures(reduceSummary() as Reduce1);
    expect(cc.title).toBe('CC½ and completeness by resolution');
    expect(cc.figure.data.map((t) => t['name'])).toEqual(['CC½', 'Completeness']);
    expect((cc.figure.data[1]['y'] as number[])[0]).toBeCloseTo(0.999);
    const x = (cc.figure.layout as { xaxis: { tickvals: number[]; ticktext: string[] } }).xaxis;
    expect(x.tickvals[0]).toBeCloseTo(1 / Number(x.ticktext[0]) ** 2);
    expect(x.ticktext.at(-1)).toBe('1.26');
    expect(strong.title).toBe('I/σ(I) by resolution');
  });

  it('set the two treatments of anisotropic data on one plot, and beside each other in a table', async () => {
    const { statistics, resolution } = reduceSummary() as { statistics: object; resolution: object };
    const summary = reduceSummary({ anisotropic: { program: 'STARANISO', statistics, resolution: { ...resolution, d_high: 1.2 } } });
    const strong = shellFigures(summary as Reduce1)[1];
    expect(strong.title).toBe('I/σ(I): the ordinary cut and STARANISO’s');
    expect(strong.figure.data.map((t) => t['name'])).toEqual(['Ordinary cut', 'STARANISO']);
    const { part } = await open(resultDocument({ summary }));
    expect(part('The two treatments').querySelector('tbody tr')?.textContent).toBe('High resolution (Å)1.261.20');
  });

  it('are not drawn without shells', () => {
    expect(shellFigures({ statistics: null })).toEqual([]);
  });
});

describe('a table’s figures', () => {
  it('have the same decimals down a column, as many as the finest was given', () => {
    expect(column([15.4, 23, 1.3, null])).toEqual(['15.4', '23.0', '1.3', '']);
    expect(column([289, 1200])).toEqual(['289', '1,200']);
    expect(column([0.98212345, 0.5])).toEqual(['0.982', '0.500']);
    expect(column(['4-fold c', null])).toEqual(['4-fold c', '']);
  });
});

describe('a diffraction image', () => {
  const picture = {
    type: 'image', title: 'Image 1, 290°', version: 1, role: 'other', label: 'Image 1',
    marks: [{ label: 'Indexed', points: [[0.5, 0.25], [0.1, 0.9]] }, { label: 'Not indexed', points: [[0.2, 0.2]] }],
    rings: [{ label: '4 Å', centre: [0.5, 0.5], radius: 0.25 }],
  };

  it('has its spots and rings drawn over it, each to be switched off', async () => {
    const files = [file('other', 'image-1.png', 'Image 1')] as ResultDocument['files'];
    const { page, settle } = await open(fit({ blocks: [picture], files }));
    const card = page.querySelector('section[aria-label="Diffraction images"]')!;
    const img = card.querySelector('img')!;
    expect(img.getAttribute('src')).toContain('image-1.png');
    Object.defineProperties(img, { naturalWidth: { value: 1000 }, naturalHeight: { value: 800 } });
    img.dispatchEvent(new Event('load'));
    await settle();
    expect(card.querySelector('svg')?.getAttribute('viewBox')).toBe('0 0 1000 800');
    expect(card.querySelector('circle')?.getAttribute('r')).toBe('250');
    expect(card.querySelectorAll('path').length).toBe(2);
    expect([...card.querySelectorAll('label')].map((l) => l.textContent?.trim())).toEqual(['Indexed (2)', 'Not indexed (1)', 'Resolution rings']);
    card.querySelectorAll('input')[1].click();
    card.querySelectorAll('input')[2].click();
    await settle();
    expect(card.querySelectorAll('path').length).toBe(1);
    expect(card.querySelector('circle')).toBeNull();
  });

  it('names a ring where it is in the picture', () => {
    const z = { w: 1000, h: 1000 };
    expect(labelAt(500, 500, 200, z)).toEqual([500, 300]);
    expect(labelAt(500, 100, 200, z)).toEqual([500, 300]); // cut off above
    expect(labelAt(500, 500, 900, z)).toBeNull();
  });
});
