import type { Collection, Crystal, Picture } from '../api/client';
import { fixed } from '../format';
import { nameOf } from '../ui/rows';

/** Shorter pauses than this between two crystals are not remarked on. */
export const GAP_S = 30 * 60;
/** A collection with no data after this long is not expected to have any. */
const DATA_WITHIN_MS = 60 * 60_000;

/** What a page shows down its timeline, newest first. */
export type Stop =
  | { kind: 'day'; id: string; text: string }
  | { kind: 'crystal'; id: string; crystal: Crystal }
  | { kind: 'gap'; id: string; text: string };

/** What a crystal is called: its sample, else its label at the beamline. */
export function titleOf(c: Crystal): string {
  return c.sample_name ?? c.crystal ?? 'Sample not known';
}

/** Where it came from, as far as is known. */
export function placeOf(c: Crystal): string {
  return [
    c.mount_seq != null ? `mount ${c.mount_seq}` : '',
    c.puck_name ? `puck ${c.puck_name}${c.puck_pos ? `, position ${c.puck_pos}` : ''}` : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

/** A collection's name: its dataset's, else what the beamline calls such a one. */
export function calledOf(c: Collection): string {
  return c.processing ? nameOf(c.processing.dataset) : (c.action ?? 'collection').replaceAll('_', ' ');
}

/** The types of collection that are told apart, in the order they are always listed. */
const TYPES = {
  run: 'run',
  multipoint: 'multipoint',
  scan4d: '4D scan',
  snapshot: 'snapshot',
  raster: 'raster',
  other: 'other',
} as const satisfies Record<Collection['type'], string>;

/** Some collections of one type: how many, its name, and its colour. */
export interface Share {
  type: string;
  name: string;
  count: number;
  colour: string;
}

export function colourOf(type: string): string {
  return type in TYPES && type !== 'other' ? `var(--t-${type})` : 'var(--mute)';
}

/** A collection's type in words: the beamline's own for one rapd3 does not know. */
export function typeOf(c: Collection): string {
  if (c.type === 'other') return (c.action ?? 'type not known').replaceAll('_', ' ');
  return c.point == null ? TYPES[c.type] : `${TYPES[c.type]} · point ${c.point + 1}`;
}

/** How many collections of each type some crystals have together. */
export function sharesOf(crystals: Crystal[]): Share[] {
  return Object.entries(TYPES)
    .map(([type, name]) => ({
      type,
      name,
      count: crystals.reduce((sum, c) => sum + (c.types[type] ?? 0), 0),
      colour: colourOf(type),
    }))
    .filter((s) => s.count);
}

/** Why a collection has no dataset. */
export function noDataOf(c: Collection, now: number): string {
  if (!c.recorded) return 'rapd3 does not process this kind of collection';
  return now - Date.parse(c.at) < DATA_WITHIN_MS ? 'no data yet' : 'no data came';
}

export function day(at: string): string {
  return new Date(at).toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' });
}

export function hourMinute(at: string): string {
  return new Date(at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}

/** A length of time, to the minute. */
export function lasting(s: number): string {
  const minutes = Math.round(s / 60);
  const [d, h, m] = [Math.floor(minutes / 1440), Math.floor(minutes / 60) % 24, minutes % 60];
  const parts = [d ? `${d} d` : '', h ? `${h} h` : '', m && !d ? `${m} min` : ''].filter(Boolean);
  return parts.join(' ') || 'under a minute';
}

const secondsFrom = (a: string, b: string) => (Date.parse(b) - Date.parse(a)) / 1000;

/** The crystals read with their collections, with the days and the pauses between them. */
export function stops(crystals: Crystal[]): Stop[] {
  const out: Stop[] = [];
  let on = '';
  crystals.forEach((crystal, i) => {
    if (!crystal.collections) return;
    const its = day(crystal.start);
    if (its !== on) out.push({ kind: 'day', id: `day ${crystal.id}`, text: its });
    on = its;
    out.push({ kind: 'crystal', id: crystal.id, crystal });
    const before = crystals[i + 1];
    const pause = before ? secondsFrom(before.end, crystal.start) : 0;
    if (pause >= GAP_S && before) {
      const text = `${lasting(pause)} with no collection started`;
      out.push({ kind: 'gap', id: `gap ${crystal.id}`, text });
    }
  });
  return out;
}

/** How a goniometer stood, and how far the camera was zoomed in. */
export function stoodAt(p: Picture): string {
  const angle = (name: string, v: number | null) => (v == null ? '' : `${name} ${tidy(v)}°`);
  return [
    angle('ω', p.omega),
    angle('κ', p.kappa),
    angle('φ', p.phi),
    p.zoom == null ? '' : `zoom ${tidy(p.zoom)}`,
  ]
    .filter(Boolean)
    .join(' · ');
}

const tidy = (v: number) => String(Number(fixed(v, 2)));

/**
 * A scale bar for a picture: a round length no longer than a quarter of its width, and
 * that length as a share of the width, so that it is right at any size it is shown.
 */
export function scaleBar(p: Picture): { label: string; percent: number } | null {
  const across = p.um_per_px?.[0];
  if (!across) return null;
  const width = across * p.width;
  const most = width / 4;
  const ten = 10 ** Math.floor(Math.log10(most));
  const um = [5, 2, 1].map((n) => n * ten).find((n) => n <= most) ?? ten;
  return { label: um >= 1000 ? `${um / 1000} mm` : `${um} µm`, percent: (100 * um) / width };
}

/** Where the beam goes through, as shares of the picture's width and height. */
export function beamAt(p: Picture): { left: number; top: number } | null {
  if (!p.beam_px) return null;
  const [x, y] = p.beam_px;
  if (x < 0 || y < 0 || x > p.width || y > p.height) return null;
  return { left: (100 * x) / p.width, top: (100 * y) / p.height };
}

/** One picture among all a page shows, and what it was taken for. */
export interface Shown {
  picture: Picture;
  title: string;
  called: string;
  datasetId: string | null;
}

/** Every picture shown, in the order they were taken. */
export function picturesOf(crystals: Crystal[]): Shown[] {
  return crystals
    .flatMap((crystal) =>
      (crystal.collections ?? []).flatMap((c) =>
        c.pictures.map((picture) => ({
          picture,
          title: titleOf(crystal),
          called: calledOf(c),
          datasetId: c.processing?.dataset.dataset_id ?? null,
        })),
      ),
    )
    .sort((a, b) => a.picture.taken_at.localeCompare(b.picture.taken_at) || (a.picture.point ?? 0) - (b.picture.point ?? 0));
}

export interface Bar {
  crystal: Crystal;
  left: number;
  width: number;
  label: string;
  shares: Share[];
}
export interface Tick {
  left: number;
  text: string;
}

const HOUR = 3_600_000;

/** The whole visit on one line: a bar for each crystal, oldest first, and days or hours. */
export function visit(crystals: Crystal[]): { bars: Bar[]; ticks: Tick[] } {
  if (!crystals.length) return { bars: [], ticks: [] };
  const first = Math.min(...crystals.map((c) => Date.parse(c.start)));
  const last = Math.max(...crystals.map((c) => Date.parse(c.end)));
  const long = Math.max(last - first, HOUR / 2);
  const share = (t: number) => (100 * (t - first)) / long;
  const bars = [...crystals].reverse().map((crystal) => {
    const shares = sharesOf([crystal]);
    const made = `${crystal.count} ${crystal.count === 1 ? 'collection' : 'collections'}`;
    return {
      crystal,
      shares,
      left: share(Date.parse(crystal.start)),
      width: share(Date.parse(crystal.end)) - share(Date.parse(crystal.start)),
      label:
        `${titleOf(crystal)}, ${day(crystal.start)} ${hourMinute(crystal.start)}, ${made}: ` +
        shares.map((s) => `${s.count} ${s.name}`).join(', '),
    };
  });
  // Days if it lasted more than one, else hours; never more than a phone has room for
  const days = long > 24 * HOUR;
  const units = long / (days ? 24 * HOUR : HOUR);
  const every = [1, 2, 3, 6, 12, 30, 90, 365].find((n) => units / n <= 6) ?? 365;
  const at = new Date(first);
  if (days) at.setHours(0, 0, 0, 0);
  else at.setMinutes(0, 0, 0);
  const ticks: Tick[] = [];
  while (at.getTime() <= first + long) {
    if (at.getTime() >= first) {
      const text = days
        ? at.toLocaleDateString([], { weekday: 'short', day: 'numeric' })
        : hourMinute(at.toISOString());
      ticks.push({ left: share(at.getTime()), text });
    }
    if (days) at.setDate(at.getDate() + every);
    else at.setHours(at.getHours() + every);
  }
  return { bars, ticks };
}
