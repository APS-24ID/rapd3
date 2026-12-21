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
