import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';

import { clock } from '../format';
import { LiveMark } from '../hub';

/** "live", "reconnecting" or "offline since 14:02" (web design, section 6). */
@Component({
  selector: 'r-live-mark',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `@if (text(); as t) {
    <span class="live" [class.down]="t !== 'live'" role="status"><span class="dot"></span>{{ t }}</span>
  }`,
  styles: `
    .live { display: inline-flex; align-items: center; gap: 6px; }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: #45d19a; animation: pl 2s infinite; }
    .down .dot { background: #e9a23b; animation: none; }
    @keyframes pl { 50% { opacity: 0.35; } }
    @media (prefers-reduced-motion: reduce) { .dot { animation: none; } }
  `,
})
export class LiveMarkView {
  private readonly mark = inject(LiveMark);
  protected readonly text = computed(() => {
    const live = this.mark.live();
    switch (live?.kind) {
      case undefined:
        return null;
      case 'connecting':
        return 'connecting';
      case 'live':
        return 'live';
      case 'reconnecting':
        return 'reconnecting';
      case 'offline':
        return `offline since ${clock(new Date(live.since).toISOString())}`;
    }
  });
}
