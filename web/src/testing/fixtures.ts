/** Made-up records in the hub's shapes, for the pages' tests. */
import type {
  Asked,
  Member,
  User,
  BeamSession,
  Dataset,
  Group,
  HubEvent,
  Processing,
  ProcessingJob,
  Project,
  ResultContext,
  ResultDocument,
  Sample,
} from '../app/api/client';

export const DATASET_ID = '6b1f79d65d2ca3a965ae8167';
export const REDUCE_ID = '6b1f79d65d2ca3a965ae8168';
export const FIT_ID = '6b1f79d65d2ca3a965ae8169';

export function dataset(over: Partial<Dataset> = {}): Dataset {
  return {
    dataset_id: DATASET_ID,
    created: '2026-12-20T10:58:00+00:00',
    source: 'example-sender',
    source_dataset_id: 'run-14',
    series_unique_id: null,
    kind: 'run',
    state: 'complete',
    first: 1,
    last: 3600,
    locations: [{ storage: 'beamline-data', key: 'group/ins_c4_master.h5', original: true, added: null }],
    beamline: null,
    run_number: null,
    sample_id: null,
    wedges: null,
    ...over,
  };
}

export function job(over: Partial<ProcessingJob> = {}): ProcessingJob {
  return {
    job_id: REDUCE_ID,
    dataset_id: DATASET_ID,
    question: 'reduce',
    pipeline: 'mxi-reduce',
    settings: {},
    requester: { kind: 'rule', id: 'reduce-when-complete@1.0' },
    priority: 0,
    standard: true,
    state: 'queued',
    attempt: 1,
    worker: null,
    waits_for: null,
    time_limit_s: 3600,
    cancel_requested: null,
    queued_at: '2026-12-20T10:59:17+00:00',
    started_at: null,
    ended_at: null,
    step: null,
    reason: null,
    partial: null,
    waiting: null,
    result_id: null,
    supersedes: null,
    inputs: null,
    result: null,
    used_by: [],
    ...over,
  };
}

export function processing(jobs: ProcessingJob[] = [job()], over: Partial<Dataset> = {}): Processing {
  return { dataset: dataset(over), jobs, known_structure: null };
}

let at = Date.parse('2026-12-20T10:59:17Z');

/** An event at the next whole second after the last one made. */
export function event(seq: number, kind: string, body: Record<string, unknown> = {}): HubEvent {
  at += 1000;
  return {
    seq,
    at: new Date(at).toISOString(),
    kind,
    dataset_id: DATASET_ID,
    job_id: kind.startsWith('job.') ? REDUCE_ID : null,
    attempt: 1,
    pipeline: 'mxi-reduce',
    question: 'reduce',
    standard: true,
    ...body,
  };
}

export function eventAt(seq: number, kind: string, iso: string, body: Record<string, unknown> = {}): HubEvent {
  return { ...event(seq, kind, body), at: iso };
}

export const PARTIAL_AFTER_INDEX = {
  cell_symmetry: {
    space_group: { number: 197, symbol: 'I 2 3' },
    cell: {
      a: { value: 78.06 },
      b: { value: 78.06 },
      c: { value: 78.06 },
      alpha: { value: 90 },
      beta: { value: 90 },
      gamma: { value: 90 },
    },
  },
  processing: { fraction_indexed: 0.96 },
};

export const RESULT_ID = '6b1f79d65d2ca3a965ae8170';
const HASH = (c: string) => c.repeat(64);

function shell(low: number, high: number, over: Record<string, number | null> = {}) {
  return {
    d_res_low: low,
    d_res_high: high,
    number_obs: 20000,
    number_unique: 1000,
    percent_possible: 99.9,
    multiplicity: 20.4,
    mean_i_over_sigma: 17.9,
    r_merge: 0.077,
    r_meas: 0.079,
    r_pim: 0.018,
    cc_half: 0.999,
    anom_percent_possible: null,
    anom_multiplicity: null,
    cc_anom: null,
    anom_slope: null,
    ...over,
  };
}

/** Shells from low to high resolution, I/σ and CC½ falling as the public insulin data's do. */
const EDGES = [39.03, 2.71, 2.15, 1.88, 1.71, 1.59, 1.49, 1.42, 1.36, 1.31, 1.26];
const SHELLS = EDGES.slice(0, -1).map((low, i) =>
  shell(low, EDGES[i + 1], {
    mean_i_over_sigma: [62.1, 44.8, 31.5, 20.6, 13.2, 8.1, 4.9, 2.8, 1.5, 0.8][i],
    cc_half: [0.999, 0.999, 0.999, 0.998, 0.995, 0.986, 0.95, 0.82, 0.6, 0.31][i],
  }),
);

/** A finished `reduce/1` result: made-up figures in the contract's shape. */
export function reduceSummary(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    negative: null,
    extras: { 'mxi.spots': 164173 },
    statistics: {
      overall: shell(39.03, 1.26, { number_unique: 21422 }),
      inner: shell(39.03, 5.63, { mean_i_over_sigma: 71.4, r_meas: 0.036 }),
      outer: shell(1.28, 1.26, { cc_half: 0.31, mean_i_over_sigma: 0.8, r_meas: 2.86 }),
      shells: SHELLS,
      isa: 29.4,
    },
    resolution: {
      d_high: 1.26,
      rule: { kind: 'cc_half', threshold: 0.3, program: null },
      estimates: [{ criterion: 'cc_half', threshold: 0.3, d: 1.26 }],
      anisotropic: null,
    },
    cell_symmetry: {
      cell: {
        a: { value: 78.0614, su: 0.0012 },
        b: { value: 78.0614, su: 0.0012 },
        c: { value: 78.0614, su: 0.0012 },
        alpha: { value: 90, su: 0 },
        beta: { value: 90, su: 0 },
        gamma: { value: 90, su: 0 },
      },
      space_group: { number: 197, symbol: 'I 2 3' },
      reindex: null,
      laue_group: 'm-3',
      laue_confidence: 0.98,
      // a stored document may leave out what the contract defaults: no screw axes here
      alternatives: [{ space_group: { number: 199, symbol: 'I 21 3' }, score: null }],
      pseudo_symmetry: null,
    },
    processing: {
      images_used: { first: 1, last: 3600, count: 3600 },
      fraction_indexed: 0.96,
      mosaicity: { value: 0.06, unit: 'degrees', definition: 'mxi.sigma_m' },
      geometry: {
        distance: { refined: 150.21, header: 150 },
        beam_centre: { refined: [156.38, 164.02], header: [156.2, 164.1] },
        wavelength: { refined: 0.9792, header: 0.9792 },
      },
      wilson_b: 14.8,
      timing: { find: 3, index: 2, integrate: 18, scale: 6, merge: 4 },
    },
    ...over,
  };
}

export function resultDocument(over: Partial<ResultDocument> = {}): ResultDocument {
  return {
    result_id: RESULT_ID,
    job_id: REDUCE_ID,
    question: 'reduce',
    summary_version: 'reduce/1',
    summary: reduceSummary(),
    blocks: [
      { type: 'keyvalue', title: 'Overall (outer shell)', version: 1, items: [{ label: 'CC½', value: '0.999 (0.31)', unit: null }] },
      {
        type: 'table',
        title: 'Statistics by resolution',
        version: 1,
        columns: [{ label: 'High', unit: 'Å' }, { label: 'CC½', unit: null }],
        rows: [[2.71, 0.999], [1.26, 0.31]],
      },
      {
        type: 'plot',
        title: 'CC½ by resolution',
        version: 1,
        figure: {
          data: [{ type: 'scatter', mode: 'lines+markers', name: 'CC½', x: [2.71, 1.26], y: [0.999, 0.31] }],
          layout: { xaxis: { autorange: 'reversed', title: { text: 'Resolution (Å)' } }, yaxis: { range: [0, 1] } },
        },
      },
      { type: 'text', title: 'Note', version: 1, text: 'Ice rings at 3.9 Å were left in.' },
      { type: 'hologram', title: 'From a later release', version: 1 },
    ],
    files: [
      { role: 'log', label: null, name: 'mxi.log', sha256: HASH('7'), size: 86016, format: 'text', where: { kind: 'storage', storage: 'results', path: 'x/mxi.log' } },
      { role: 'merged', label: null, name: 'merged.mtz', sha256: HASH('3'), size: 1468006, format: 'mtz', where: { kind: 'storage', storage: 'results', path: 'x/merged.mtz' } },
    ],
    provenance: {
      request: {
        requester: { kind: 'rule', id: 'reduce-when-complete@1.0' },
        at: '2026-12-20T10:51:50+00:00',
        question: 'reduce',
        pipeline: 'mxi-reduce',
        settings_given: {},
        settings: { resolution_rule: 'cc_half', cc_half_limit: 0.3 },
      },
      execution: {
        pipeline: 'mxi-reduce',
        pipeline_version: '0.4.0',
        rapd3_version: '0.4.0',
        worker: { id: 'studio-1', host: null },
        started: '2026-12-20T10:51:56+00:00',
        ended: '2026-12-20T10:52:29+00:00',
        outcome: 'succeeded',
        programs: [
          { name: 'mxi', version: '1.3.5', command: ['mxi', 'import', 'ins_c4_master.h5'] },
          { name: 'mxi', version: '1.3.5', command: ['mxi', 'merge', 'scaled.rflx'] },
        ],
        conversions: [],
        natives: [],
      },
      lineage: [],
      inputs: [
        {
          kind: 'dataset',
          dataset_id: DATASET_ID,
          master: '/data/group/ins_c4_master.h5',
          first: 1,
          last: 3600,
          files: [{ name: 'ins_c4_master.h5', sha256: HASH('a'), size: 1 }],
        },
      ],
      input_hash: HASH('0'),
    },
    supersedes: null,
    record_hash: HASH('9'),
    annotations: [],
    ...over,
  };
}

export function resultContext(over: Partial<ResultContext> = {}): ResultContext {
  return {
    result: {
      result_id: RESULT_ID,
      attempt: 1,
      question: 'reduce',
      outcome: 'succeeded',
      created: '2026-12-20T10:52:30+00:00',
      record_hash: HASH('9'),
      space_group_number: 197,
      space_group: 'I 2 3',
      d_high: 1.26,
      percent_possible: 99.9,
      lattice: null,
      r_free: null,
      negative_reason: null,
      negative_message: null,
      supersedes: null,
      superseded_by: null,
    },
    job: job({ state: 'succeeded', worker: 'studio-1', result_id: RESULT_ID }),
    dataset: dataset(),
    ledger: { seq: 1204, entry_hash: HASH('e'), time: '2026-12-20T10:52:30+00:00' },
    ...over,
  };
}

/** A characterisation of a snapshot pair, as `mxi-characterise` gives it. */
export function characteriseSummary(): Record<string, unknown> {
  const v = (value: number) => ({ value, su: null });
  const cell = (a: number, b: number, c: number, al = 90, be = 90, ga = 90) => ({
    a: v(a), b: v(b), c: v(c), alpha: v(al), beta: v(be), gamma: v(ga),
  });
  return {
    images: [
      { image: 1, omega: 290, width: 1, spots: 1030, indexed: 1028 },
      { image: 2, omega: 380, width: 1, spots: 923, indexed: 818 },
    ],
    lattice: {
      cell: cell(57.704, 57.664, 149.8, 89.877, 89.962, 90.033),
      lattice: { lattice: 'tP', cell: cell(57.684, 57.684, 149.8), distortion: 0.128 },
      alternatives: [
        { lattice: 'oC', cell: cell(81.554, 81.601, 149.8), distortion: 0.128 },
        { lattice: 'aP', cell: cell(57.664, 57.704, 149.8, 90.04, 90.12, 90.03), distortion: 0 },
      ],
      indexed_fraction: 0.9981,
      from_images: [1],
    },
    resolution_estimate: { d: 1.98, method: 'spot extent (mxi index)' },
    mosaicity: null,
    angles_from: 'signal',
    strategy: null,
    strategy_missing: 'DIALS is not installed on this worker.',
    negative: null,
    extras: {},
  };
}

/** A `characterise/1` strategy, as the contract writes it. */
export function strategy(): Record<string, unknown> {
  const plan = (over: object) => ({
    start: 211, range: 94, oscillation: 0.1, images: 940, exposure: 0.02, transmission: 6.25,
    distance: 173, time: 18.8, d_cc_half: 1.52, d_i_over_sigma: 1.6, completeness: 99.6,
    anom_completeness: 92.7, multiplicity: 3.5, limited_by: ['multiplicity aim'], notes: [], ...over,
  });
  return {
    native: plan({}),
    anomalous: plan({ range: 360, images: 3600, multiplicity: 12.2, d_cc_half: null }),
    point_group: '4',
    lattice: 'tP',
    from_images: [1, 2],
    assumed_limits: [],
    notes: ['no flux: no dose is computed'],
  };
}

/** A model fitted, as `fit-ligand/1` gives it. */
export function fitSummary(over: Record<string, unknown> = {}): Record<string, unknown> {
  const blob = (peak_sigma: number, volume: number, number: string) => ({
    position: [1, 2, 3], peak_sigma, volume, score: peak_sigma, nearest: [{ chain: 'A', number, name: 'SER', distance: 3.1 }],
  });
  return {
    model: { file_name: 'apo.cif', placement: 'rigid_body', program: 'refmac5' },
    refinement: {
      r_work: { before: 0.271, after: 0.192 }, r_free: { before: 0.284, after: 0.214 },
      rmsd_bonds: 0.0113, rmsd_angles: 1.91, d_high: 1.48, cycles: 8, program: 'refmac5', version: '5.8',
    },
    free_set: { kind: 'fresh' },
    blobs: [blob(14.8, 36, '36'), blob(4.7, 20, '41'), blob(4.1, 12, '50'), blob(3.9, 9, '62')],
    negative: null,
    ...over,
  };
}

export const PICTURE_ID = '6b1f79d65d2ca3a965ae8171';

/** The job that draws pictures of the fit `FIT_ID`. */
export function pictureJob(over: Partial<ProcessingJob> = {}): ProcessingJob {
  return job({
    job_id: '6b1f79d65d2ca3a965ae8172',
    question: 'picture-fit',
    pipeline: 'dimple-pictures',
    standard: false,
    inputs: [{ as: 'model', kind: 'result', job_id: FIT_ID, role: 'model' }],
    ...over,
  });
}

export function pictureDocument(summary: Record<string, unknown> = {}): ResultDocument {
  const names = { 'Site 1, view 1': 'one.png', 'Site 2, view 1': 'two.png' };
  return resultDocument({
    result_id: PICTURE_ID,
    question: 'picture-fit',
    summary_version: 'picture-fit/1',
    summary: { pictures: Object.keys(names).map((label, i) => ({ label, site: i + 1, view: 1 })), not_drawn: 0, ...summary },
    blocks: Object.keys(names).map((label) => ({ type: 'image', title: label, version: 1, role: 'other', label, caption: null })),
    files: Object.entries(names).map(([label, name]) => ({
      role: 'other', label, name, sha256: HASH('5'), size: 1000, format: 'png', where: { kind: 'storage' },
    })) as ResultDocument['files'],
  });
}

const KEPT = {
  source: null,
  fed: [],
  retired: null,
  created: '2026-12-20T09:00:00.000+00:00',
  updated: '2026-12-20T09:00:00.000+00:00',
};

export function group(over: Partial<Group> = {}): Group {
  return {
    ...KEPT,
    group_id: 'g1',
    group_name: 'Example group',
    short_name: null,
    institution: null,
    inst_short: null,
    status: 'ACTIVE',
    ...over,
  };
}

export function session(over: Partial<BeamSession> = {}): BeamSession {
  return {
    ...KEPT,
    session_id: 's1',
    group_id: 'g1',
    session_number: 42,
    beamline: 'X',
    start_time: '2026-12-20T15:00:00.000+00:00',
    end_time: '2026-12-21T15:00:00.000+00:00',
    status: 'CREATED',
    proprietary: false,
    filespace: null,
    support_id: null,
    ...over,
  };
}

export function project(over: Partial<Project> = {}): Project {
  return {
    ...KEPT,
    project_id: 'p1',
    group_id: 'g1',
    project_name: 'Lysozyme',
    status: 'CREATED',
    comments: null,
    project_priority: null,
    protein_seq: [],
    pdbs: [],
    ligand: null,
    element: null,
    spacegroup: null,
    unit_cell: null,
    min_res: null,
    required_res: null,
    collection_type: null,
    collection_strategy: null,
    collection_energy: null,
    structure_solution_type: null,
    processingToggle: true,
    structureSolutionToggle: true,
    session_ids: [],
    ...over,
  };
}

export function sample(over: Partial<Sample> = {}): Sample {
  return {
    ...KEPT,
    sample_id: 'x1',
    group_id: 'g1',
    project_id: 'p1',
    sample_name: 'lyso-1',
    puck_name: null,
    puck_pos: null,
    status: 'CREATED',
    current: true,
    conditions: null,
    comments: [],
    experiment_mode: null,
    sample_priority: null,
    session_ids: ['s1'],
    ligand: null,
    group_label: null,
    ...over,
  };
}

export function user(over: Partial<User> = {}): User {
  return {
    ...KEPT,
    user_id: 'u1',
    user_name: 'Ada Example',
    short_name: null,
    email: 'ada@example.org',
    staff: false,
    status: 'ACTIVE',
    subject: null,
    ...over,
  };
}

export function member(over: Partial<Member> = {}): Member {
  return {
    user_id: 'u1',
    user_name: 'Ada Example',
    email: 'ada@example.org',
    status: 'ACTIVE',
    roles: ['member'],
    ...over,
  };
}

/** A change asked of the system the records live in. */
export function asked(over: Partial<Asked> = {}): Asked {
  return {
    change_id: 'c1',
    system: 'Example home',
    record: 'membership',
    record_id: 'm1',
    group_id: 'g1',
    action: 'make',
    name: 'Bob Example',
    fields: [],
    by: { kind: 'person', id: 'u1', name: 'Ada Example' },
    at: '2026-12-20T09:00:00.000+00:00',
    state: 'waiting',
    reason: null,
    answered: null,
    ...over,
  };
}
