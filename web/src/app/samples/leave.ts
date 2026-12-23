import type { CanDeactivateFn } from '@angular/router';

/** A page with work that leaving would lose. */
export interface Unsaved {
  unsaved(): boolean;
}

export const askToLeave: CanDeactivateFn<Unsaved> = (page) =>
  !page?.unsaved() || globalThis.confirm('Leave without saving? Your changes will be lost.');
