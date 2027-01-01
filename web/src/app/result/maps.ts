import { ChangeDetectionStrategy, Component, DestroyRef, ElementRef, PendingTasks, computed, inject, input, signal, viewChild } from '@angular/core';

import { whenNear } from '../ui/near';
import type { ResultFiles } from './files';
import type { FitLigand1 } from './fit-ligand1';

/** What the viewer's page is given (`public/viewer/viewer.js`). */
interface Shown {
  model: ArrayBuffer;
  name: string;
  maps: ArrayBuffer;
  sites: { label: string; at: [number, number, number] }[];
}

/** A fit's model and maps, if the page may read both. */
export function mapFiles(files: ResultFiles | null): { model: string; maps: string } | null {
  const named = (role: string) => files?.files.find((f) => f.role === role)?.name;
  const [model, maps] = [named('model'), named('map_coefficients')];
  return model && maps ? { model, maps } : null;
}

/**
 * A fit's model in its maps, to turn, for a program that has no report of its own. The
 * drawing is GemmiMol's, in a page of its own in a frame: see `public/viewer/index.html`.
 * The files are read once the page has nearly been scrolled here.
 */
@Component({
  selector: 'r-maps',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="card" aria-label="The model in its maps">
      <div class="hd">
        <h2>The model in its maps</h2>
        @if (state() === 'shown' && canFill) {
          <button type="button" class="btn" (click)="fill()">Full screen</button>
        }
      </div>
      @if (problem(); as p) {
        <p class="note problem" role="alert">The model could not be drawn: {{ p }}. Its files are below, to open in Coot.</p>
      } @else {
        @if (near()) {
          <iframe #frame src="viewer/index.html" title="The model in its maps, to turn" allow="fullscreen"></iframe>
        } @else {
          <div class="wait"></div>
        }
        <p class="sub" style="margin: 8px 0 0">
          Drag to turn, right-drag or pinch to zoom, and click an atom to go to it. Blue is 2mFo−DFc; green and red are
          mFo−DFc. {{ sites().length ? 'Each site is density the model does not explain.' : '' }}
        </p>
      }
    </section>
  `,
  styles: `
    iframe, .wait { display: block; width: 100%; height: min(720px, 80vh); min-height: 420px; border: 1px solid var(--line); border-radius: 6px; background: var(--panel); }
    .btn { margin-bottom: 8px; }
  `,
})
export class Maps {
  readonly files = input.required<ResultFiles>();
  readonly summary = input.required<FitLigand1>();

  private readonly tasks = inject(PendingTasks);
  private readonly frame = viewChild<ElementRef<HTMLIFrameElement>>('frame');

  protected readonly near = signal(false);
  protected readonly state = signal<'waiting' | 'shown'>('waiting');
  protected readonly problem = signal<string | null>(null);
  protected readonly canFill = 'requestFullscreen' in HTMLElement.prototype;
  protected readonly sites = computed(() =>
    (this.summary().blobs ?? []).map((b, i) => ({ label: `Site ${i + 1}`, at: b.position as [number, number, number] })),
  );

  constructor() {
    const heard = (event: MessageEvent) => this.hear(event);
    window.addEventListener('message', heard);
    inject(DestroyRef).onDestroy(() => window.removeEventListener('message', heard));
    whenNear(() => this.near.set(true));
  }

  protected fill(): void {
    void this.frame()?.nativeElement.requestFullscreen().catch(() => {});
  }

  private hear(event: MessageEvent): void {
    const viewer = this.frame()?.nativeElement.contentWindow;
    if (!viewer || event.source !== viewer || event.origin !== location.origin) return;
    if (event.data?.ready) void this.tasks.run(() => this.give(viewer));
    if (event.data?.shown) this.state.set('shown');
    if (event.data?.problem) this.problem.set(String(event.data.problem));
  }

  private async give(viewer: Window): Promise<void> {
    try {
      const files = this.files();
      const named = mapFiles(files)!;
      const [model, maps] = await Promise.all([named.model, named.maps].map((n) => read(files.href(n))));
      const shown: Shown = { model, name: named.model, maps, sites: this.sites() };
      viewer.postMessage(shown, location.origin, [model, maps]);
    } catch (error) {
      this.problem.set(error instanceof Error ? error.message : String(error));
    }
  }
}

async function read(url: string): Promise<ArrayBuffer> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`the hub answered ${response.status}`);
  return response.arrayBuffer();
}
