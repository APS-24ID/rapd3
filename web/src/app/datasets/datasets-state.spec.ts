import { dataset, event } from '../../testing/fixtures';
import { applyToList, masterKey } from './datasets-state';

describe('the list of recent datasets', () => {
  it('changes a listed dataset’s state from its events', () => {
    const list = [dataset({ state: 'collecting' }), dataset({ dataset_id: 'other' })];
    const got = applyToList(list, { ...event(5, 'dataset.complete'), job_id: null });
    expect(got.unknown).toBe(false);
    expect(got.datasets.map((d) => d.state)).toEqual(['complete', 'complete']);
    expect(got.datasets[1]).toBe(list[1]);
  });

  it('says when an event is about a dataset not on the page', () => {
    const got = applyToList([dataset()], { ...event(5, 'dataset.collecting'), dataset_id: 'new' });
    expect(got).toEqual({ datasets: [dataset()], unknown: true });
  });

  it('shows the master file by name', () => {
    expect(masterKey(dataset())).toBe('group/ins_c4_master.h5');
    expect(masterKey(dataset({ locations: [] }))).toBe('');
  });
});
