import type { Dataset } from '../api/client';

export const PAGE_SIZE = 50;

/** The master file, or the first location given. */
export function masterKey(d: Dataset): string {
  return (d.locations.find((l) => l.original) ?? d.locations[0])?.key ?? '';
}
