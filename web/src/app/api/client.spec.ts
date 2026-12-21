import { EVENTS_PAGE, HubError, SEQ_HEADER, hubClient, resultFile } from './client';

const BASE = 'http://hub.test';

function reply(body: unknown, { status = 200, seq = '7' as string | null } = {}): Response {
  const headers = new Headers({ 'content-type': 'application/json' });
  if (seq !== null) headers.set(SEQ_HEADER, seq);
  return new Response(JSON.stringify(body), { status, headers });
}

function fakeFetch(...replies: Response[]) {
  const asked: URL[] = [];
  const fetch = async (input: RequestInfo | URL) => {
    asked.push(new URL(input instanceof Request ? input.url : String(input)));
    const next = replies.shift();
    if (!next) throw new Error('no more replies');
    return next;
  };
  return { asked, fetch: fetch as typeof globalThis.fetch };
}

describe('the hub client', () => {
  it('reads a page of datasets with the seq it was read at', async () => {
    const page = { datasets: [], next: null };
    const { asked, fetch } = fakeFetch(reply(page, { seq: '42' }));
    const got = await hubClient(BASE, fetch).datasets({ before: 'abc', limit: 2 });
    expect(got).toEqual({ data: page, seq: 42 });
    expect(asked[0].pathname).toBe('/api/v1/datasets');
    expect(asked[0].searchParams.get('before')).toBe('abc');
    expect(asked[0].searchParams.get('limit')).toBe('2');
  });

  it('reads a dataset’s processing at its seq', async () => {
    const read = { dataset: { dataset_id: 'd1' }, jobs: [] };
    const { asked, fetch } = fakeFetch(reply(read, { seq: '0' }));
    const got = await hubClient(BASE, fetch).processing('d1');
    expect(got.seq).toBe(0);
    expect(got.data.dataset.dataset_id).toBe('d1');
    expect(asked[0].pathname).toBe('/api/v1/datasets/d1/processing');
  });

  it('refuses a read that has no seq: the page could not follow on from it', async () => {
    const { fetch } = fakeFetch(reply({ datasets: [], next: null }, { seq: null }));
    await expect(hubClient(BASE, fetch).datasets()).rejects.toThrow(/Rapd3-Event-Seq/);
  });

  it('says what the hub said when it refuses', async () => {
    const { fetch } = fakeFetch(reply({ detail: 'no dataset d9' }, { status: 404 }));
    const error = await hubClient(BASE, fetch)
      .processing('d9')
      .catch((e: unknown) => e);
    expect(error).toBeInstanceOf(HubError);
    expect((error as HubError).status).toBe(404);
    expect((error as HubError).message).toBe('404: no dataset d9');
  });

  it('reads all of a dataset’s events, page by page', async () => {
    const events = (from: number, n: number) =>
      Array.from({ length: n }, (_, i) => ({
        seq: from + i,
        at: '2026-12-20T10:00:00Z',
        kind: 'job.step',
        dataset_id: 'd1',
        job_id: 'j1',
      }));
    const { asked, fetch } = fakeFetch(reply(events(1, EVENTS_PAGE)), reply(events(EVENTS_PAGE + 1, 3)));
    const got = await hubClient(BASE, fetch).datasetEvents('d1');
    expect(got.length).toBe(EVENTS_PAGE + 3);
    expect(asked.map((u) => u.searchParams.get('after'))).toEqual(['0', String(EVENTS_PAGE)]);
    expect(asked[0].searchParams.get('dataset_id')).toBe('d1');
  });

  it('reads a result, what surrounds it, and its log as text', async () => {
    const { asked, fetch } = fakeFetch(
      reply({ result_id: 'r1', summary: {} }),
      reply({ result: { result_id: 'r1' }, job: null, dataset: null, ledger: null }),
      new Response('==== mxi import\n', { headers: { 'content-type': 'application/octet-stream' } }),
      new Response('gone', { status: 404, statusText: 'Not Found' }),
    );
    const hub = hubClient(BASE, fetch);
    expect((await hub.result('r1')).result_id).toBe('r1');
    expect((await hub.resultContext('r1')).ledger).toBeNull();
    expect(await hub.resultText('r1', 'mxi.log')).toBe('==== mxi import\n');
    await expect(hub.resultText('r1', 'old.log')).rejects.toThrow('404: Not Found');
    expect(asked.map((u) => u.pathname)).toEqual([
      '/api/v1/results/r1',
      '/api/v1/results/r1/context',
      '/api/v1/results/r1/files/mxi.log',
      '/api/v1/results/r1/files/old.log',
    ]);
    expect(resultFile('r1', 'a b#.mtz')).toBe('/api/v1/results/r1/files/a%20b%23.mtz');
  });
});
