/**
 * Changing a draft of projects and pucks (sample sheet note, section 7). Every
 * function gives a new draft and leaves the one it was given as it was, which is
 * what lets a page undo. What is right or wrong is the hub's to say.
 */
import type { Cell, Draft, Item, Now, Plan, Puck, Row, SampleRow } from '../api/client';

/** The grid's columns, as in the sheet. */
export const COLUMNS = [
  { field: 'sample_name', label: 'Sample' },
  { field: 'project_name', label: 'Project' },
  { field: 'experiment_mode', label: 'Mode' },
  { field: 'ligand', label: 'Ligand' },
  { field: 'group_label', label: 'Label' },
  { field: 'sample_priority', label: 'Priority' },
  { field: 'conditions', label: 'Conditions' },
  { field: 'comments', label: 'Comments' },
] as const;

const LABELS: Record<string, string> = {
  ...Object.fromEntries(COLUMNS.map((c) => [c.field, c.label])),
  puck_name: 'Puck',
  puck_pos: 'Position',
  project_id: 'Project',
  session_ids: 'Sessions',
  collection_type: 'Collection',
  collection_strategy: 'Strategy',
  collection_energy: 'Energy',
  structure_solution_type: 'Structure solution',
  element: 'Anomalous scatterer',
  min_res: 'Minimum resolution',
  required_res: 'Resolution wanted',
  spacegroup: 'Space group',
  unit_cell: 'Unit cell',
  pdbs: 'PDB codes',
  protein_seq: 'Sequence',
};

export const labelOf = (field: string): string => LABELS[field] ?? field.replace(/_/g, ' ');

/** Whether a row's field is another system's, so that it is not changed here. */
export type Locked = (row: Row, field: string) => boolean;

/** Some rows and columns of a puck, by their places in the grid; ends included. */
export interface Block {
  top: number;
  bottom: number;
  left: number;
  right: number;
}

export const EMPTY: Draft = { projects: [], pucks: [], columns: {}, ignored: [] };

/** A cell as text; one that Excel spoilt, as what it holds. */
export function said(cell: Cell | undefined): string {
  if (cell === null || cell === undefined) return '';
  return typeof cell === 'object' ? cell.read : String(cell);
}

/** Whether a position has a sample, by the hub's own rule. */
export function named(row: SampleRow): boolean {
  const name = row.values['sample_name'];
  if (name && typeof name === 'object') return true;
  return !['', 'empty'].includes(said(name).trim().toLowerCase());
}

const blankRow = (position: number): SampleRow => ({ position, values: {}, take: {} });

/** A puck with a row for every position, in order; rows of no usable position last. */
export function whole(puck: Puck, positions: number): Puck {
  const there = new Set(puck.samples.map((r) => r.position));
  const samples = [...puck.samples];
  for (let n = 1; n <= positions; n++) if (!there.has(n)) samples.push(blankRow(n));
  samples.sort((a, b) => (a.position ?? Infinity) - (b.position ?? Infinity) || 0);
  return { ...puck, samples };
}

export const blankPuck = (positions: number, over: Partial<Puck> = {}): Puck =>
  whole({ name: null, samples: [], keep: [], ...over }, positions);

function withPuck(draft: Draft, p: number, change: (puck: Puck) => Puck): Draft {
  return { ...draft, pucks: draft.pucks.map((puck, i) => (i === p ? change(puck) : puck)) };
}

function withRows(
  draft: Draft,
  p: number,
  change: (row: SampleRow, k: number) => SampleRow,
): Draft {
  return withPuck(draft, p, (puck) => ({ ...puck, samples: puck.samples.map(change) }));
}

function put<R extends Row>(row: R, field: string, value: Cell): R {
  const { [field]: _, ...take } = row.take;
  return { ...row, values: { ...row.values, [field]: value === '' ? null : value }, take };
}

export function setPuck(draft: Draft, p: number, over: Partial<Puck>): Draft {
  return withPuck(draft, p, (puck) => ({ ...puck, ...over }));
}

export function setCell(draft: Draft, p: number, k: number, field: string, value: string): Draft {
  return withRows(draft, p, (row, i) => (i === k ? put(row, field, value) : row));
}

export function setProject(draft: Draft, i: number, field: string, value: string): Draft {
  const projects = draft.projects.map((row, n) => (n === i ? put(row, field, value) : row));
  return { ...draft, projects };
}

export function addProject(draft: Draft, name: string): Draft {
  return {
    ...draft,
    projects: [...draft.projects, { values: { project_name: name || null }, take: {} }],
  };
}

export function dropProject(draft: Draft, i: number): Draft {
  return { ...draft, projects: draft.projects.filter((_, n) => n !== i) };
}

/** Whose value to take, of one changed both here and in rapd3 since. */
export function choose(draft: Draft, where: string, field: string, whose: 'mine' | 'theirs'): Draft {
  const [kind, p, k] = where.split('/');
  const take = <R extends Row>(row: R): R => ({ ...row, take: { ...row.take, [field]: whose } });
  if (kind === 'projects') {
    return { ...draft, projects: draft.projects.map((r, i) => (i === +p ? take(r) : r)) };
  }
  return withRows(draft, +p, (row, i) => (i === +k ? take(row) : row));
}

/** Do not retire this sample, though its position is now empty. */
export function keep(draft: Draft, sampleId: string): Draft {
  return { ...draft, pucks: draft.pucks.map((p) => ({ ...p, keep: [...p.keep, sampleId] })) };
}

/** The cells of a block of text, as Excel puts it on the clipboard. */
export function parseCells(text: string): string[][] {
  const rows: string[][] = [[]];
  let cell = '';
  let quoted = false;
  const s = text.replace(/\r\n?/g, '\n').replace(/\n$/, '');
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (quoted) {
      if (c === '"' && s[i + 1] === '"') cell += s[++i];
      else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"' && cell === '') quoted = true;
    else if (c === '\t' || c === '\n') {
      rows[rows.length - 1].push(cell);
      cell = '';
      if (c === '\n') rows.push([]);
    } else cell += c;
  }
  rows[rows.length - 1].push(cell);
  return rows;
}

/** A block as text that Excel takes as cells. */
export function copyCells(puck: Puck, b: Block): string {
  return puck.samples
    .slice(b.top, b.bottom + 1)
    .map((row) =>
      COLUMNS.slice(b.left, b.right + 1)
        .map((c) => {
          const text = said(row.values[c.field]);
          return /["\t\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
        })
        .join('\t'),
    )
    .join('\n');
}

/**
 * Puts cells into the grid from a block's first cell on; a single cell fills the whole
 * block. Those beyond the grid, or of fields that are locked, are not put.
 */
export function pasteCells(
  draft: Draft,
  p: number,
  at: Block,
  cells: string[][],
  locked: Locked,
): Draft {
  const one = cells.length === 1 && cells[0].length === 1 ? cells[0][0] : null;
  return withRows(draft, p, (row, k) => {
    COLUMNS.forEach(({ field }, c) => {
      const inside = k >= at.top && k <= at.bottom && c >= at.left && c <= at.right;
      const text = one !== null ? (inside ? one : undefined) : cells[k - at.top]?.[c - at.left];
      if (text !== undefined && !locked(row, field)) row = put(row, field, text.trim());
    });
    return row;
  });
}

/** `lyso_{01}` as the name of the nth: lyso_01, lyso_02; null if it has no number. */
export function numbered(pattern: string, n: number): string | null {
  const found = /\{(\d+)\}/.exec(pattern);
  if (!found) return null;
  const number = String(Number(found[1]) + n).padStart(found[1].length, '0');
  return pattern.replace(found[0], number);
}

/** Names from a pattern between two rows; with `unnamed`, only where there is none. */
export function nameRows(
  draft: Draft,
  p: number,
  top: number,
  bottom: number,
  pattern: string,
  locked: Locked,
  unnamed = false,
): Draft {
  let n = 0;
  return withRows(draft, p, (row, k) => {
    if (unnamed && named(row)) return row;
    if (k < top || k > bottom || locked(row, 'sample_name')) return row;
    return put(row, 'sample_name', numbered(pattern, n++) ?? pattern);
  });
}

/** One value for a field of every sample between two rows; empty positions stay so. */
export function fill(
  draft: Draft,
  p: number,
  top: number,
  bottom: number,
  field: string,
  value: string,
  locked: Locked,
): Draft {
  return withRows(draft, p, (row, k) =>
    k >= top && k <= bottom && named(row) && !locked(row, field) ? put(row, field, value) : row,
  );
}

/** The block's first row into the rest of it. */
export function fillDown(draft: Draft, p: number, b: Block, locked: Locked): Draft {
  const first = draft.pucks[p].samples[b.top];
  return withRows(draft, p, (row, k) => {
    if (k <= b.top || k > b.bottom) return row;
    for (const { field } of COLUMNS.slice(b.left, b.right + 1)) {
      if (!locked(row, field)) row = put(row, field, said(first.values[field]));
    }
    return row;
  });
}

/** Positions with nothing in them: a sample put there next is another one. */
export function emptyRows(draft: Draft, p: number, top: number, bottom: number): Draft {
  return withRows(draft, p, (row, k) =>
    k < top || k > bottom ? row : { position: row.position, row: row.row, values: {}, take: {} },
  );
}

/** Two rows change places, each with its sample's identity. */
export function swapRows(draft: Draft, p: number, a: number, b: number): Draft {
  return withPuck(draft, p, (puck) => {
    const samples = [...puck.samples];
    if (!samples[a] || !samples[b] || a === b) return puck;
    samples[a] = { ...puck.samples[b], position: puck.samples[a].position };
    samples[b] = { ...puck.samples[a], position: puck.samples[b].position };
    return { ...puck, samples };
  });
}

/** A puck's samples as new ones: the start of another puck. */
export function copied(puck: Puck): SampleRow[] {
  return puck.samples.filter(named).map((r) => ({ ...r, id: null, row: null, take: {} }));
}

/** Rows of a draft that a plan would not save. */
export function leftOut(draft: Draft, plan: Plan): Set<string> {
  const saved = new Set(plan.items.map((i) => i.where));
  const wrong = new Set(plan.problems.filter((p) => p.level === 'error').map((p) => p.where));
  const out = new Set<string>();
  draft.projects.forEach((_, i) => {
    if (!saved.has(`projects/${i}`)) out.add(`projects/${i}`);
  });
  draft.pucks.forEach((puck, p) =>
    puck.samples.forEach((row, k) => {
      const where = `pucks/${p}/${k}`;
      if (named(row) ? !saved.has(where) : wrong.has(where)) out.add(where);
    }),
  );
  return out;
}

/**
 * What is still to be saved after a save that left rows out: those rows, put into
 * their pucks as these now are.
 */
export function remaining(draft: Draft, plan: Plan, now: Now): Draft {
  const out = leftOut(draft, plan);
  const current = new Set(now.draft.pucks.flatMap((p) => p.samples.map((s) => s.id)));
  const kept = (row: SampleRow): SampleRow => ({
    ...row,
    id: row.id && current.has(row.id) ? row.id : null,
  });
  return {
    ...draft,
    taken: now.draft.taken,
    group_id: now.draft.group_id,
    ignored: [],
    projects: draft.projects.filter((_, i) => out.has(`projects/${i}`)),
    pucks: draft.pucks.flatMap((puck, p) => {
      const rows = puck.samples.filter((_, k) => out.has(`pucks/${p}/${k}`)).map(kept);
      if (!rows.length) return [];
      const name = plan.pucks.find((q) => q.where === `pucks/${p}`)?.name;
      const here = now.draft.pucks.find((q) => q.name === name)?.samples ?? [];
      const theirs = new Set(rows.map((r) => r.position));
      const ids = new Set(rows.map((r) => r.id).filter(Boolean));
      const rest = here.filter((r) => !theirs.has(r.position) && !ids.has(r.id));
      return [
        whole({ ...puck, name: name ?? puck.name, filling: null, samples: [...rest, ...rows] }, now.positions),
      ];
    }),
  };
}

export type Tally = Record<Item['action'] | 'moved', number>;

/** How many records of a kind would be made, changed and so on. One moved is not also changed. */
export function tally(plan: Plan, kind: Item['kind']): Tally {
  const t: Tally = { create: 0, change: 0, moved: 0, same: 0, retire: 0, set_aside: 0 };
  for (const i of plan.items) {
    if (i.kind !== kind) continue;
    const moved = i.action === 'change' && ('puck_pos' in i.changes || 'puck_name' in i.changes);
    t[moved ? 'moved' : i.action]++;
  }
  return t;
}

export function tallySaid(t: Tally): string {
  const words: [keyof Tally, string][] = [
    ['create', 'new'],
    ['change', 'changed'],
    ['moved', 'moved'],
    ['retire', 'to retire'],
    ['set_aside', 'set aside'],
    ['same', 'the same'],
  ];
  return words.flatMap(([k, w]) => (t[k] ? [`${t[k]} ${w}`] : [])).join(' · ') || 'none';
}

/** How many records saving would write. */
export const toSave = (plan: Plan): number => plan.items.filter((i) => i.action !== 'same').length;

/** A value in a plan, in words. */
export function valueSaid(field: string, value: unknown, plan: Plan, draft: Draft): string {
  if (value === null || value === undefined || value === '') return '—';
  if (Array.isArray(value)) {
    if (field === 'session_ids') return String(value.length);
    return value.join(', ') || '—';
  }
  if (typeof value === 'object') return Object.values(value).join(' ');
  if (field === 'project_id') {
    const made = /^new:projects\/(\d+)$/.exec(String(value));
    if (made) return said(draft.projects[+made[1]]?.values['project_name']);
    return plan.names[String(value)] ?? String(value);
  }
  return String(value);
}
