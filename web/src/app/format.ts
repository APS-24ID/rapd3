/** How figures and times read on the pages (web design, section 9). */

export function clock(at: string | null | undefined): string {
  if (!at) return '';
  const d = new Date(at);
  return Number.isNaN(d.getTime()) ? at : d.toLocaleTimeString([], { hour12: false });
}

export function dateTime(at: string | null | undefined): string {
  if (!at) return '';
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return at;
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  return sameDay ? time : `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${time}`;
}

export function seconds(s: number | null | undefined): string {
  if (s === null || s === undefined || !Number.isFinite(s)) return '';
  if (s < 60) return `${Math.round(s)} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ${Math.round(s % 60)} s`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** The time from one moment to another, in seconds. */
export function between(from: string | null | undefined, to: number): number | null {
  if (!from) return null;
  const t = Date.parse(from);
  return Number.isNaN(t) ? null : Math.max(0, (to - t) / 1000);
}

/** A file's name without its folders: pages show the master file's name, not its path. */
export function fileName(key: string | null | undefined): string {
  if (!key) return '';
  return key.split(/[\\/]/).pop() ?? key;
}

export function fixed(value: unknown, digits: number): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '';
}

export function images(first: number | null | undefined, last: number | null | undefined): string {
  if (first == null && last == null) return '';
  if (first != null && last != null) return `${first.toLocaleString()}–${last.toLocaleString()}`;
  return String(first ?? last);
}

/** A count with its thousands marked, or nothing. */
export function count(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toLocaleString() : '';
}

/** A file's size in the units people read. */
export function bytes(size: number | null | undefined): string {
  if (size == null || !Number.isFinite(size)) return '';
  if (size < 1024) return `${size} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = size / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v < 10 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}

/** A hash's first and last few digits: enough to match it by eye. */
export function shortHash(hash: string | null | undefined): string {
  if (!hash) return '';
  return hash.length > 14 ? `${hash.slice(0, 6)}…${hash.slice(-4)}` : hash;
}

/**
 * A value with its standard uncertainty in the last digits, as crystallographers
 * write it: 57.7415(1). Without an uncertainty, `plain` decimals.
 */
export function withSu(value: number | null | undefined, su: number | null | undefined, plain = 2): string {
  if (value == null || !Number.isFinite(value)) return '';
  if (su == null || !(su > 0) || !Number.isFinite(su)) {
    return Number.isInteger(value) ? String(value) : value.toFixed(plain);
  }
  let places = Math.max(0, -Math.floor(Math.log10(su)));
  let digits = Math.round(su * 10 ** places);
  if (digits >= 10 && places > 0) {
    // 0.0096 rounds to 10 in the third place: one place fewer
    places -= 1;
    digits = Math.round(su * 10 ** places);
  }
  places = Math.min(places, 6);
  return `${value.toFixed(places)}(${digits})`;
}

/** A time with its date and year, for what may be long past or yet to come. */
export function fullDate(at: string | null | undefined): string {
  if (!at) return '';
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return at;
  const day = d.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' });
  return `${day} ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })}`;
}
