import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  PendingTasks,
  afterNextRender,
  effect,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';

/**
 * A result's `report`: a page of its own that a program wrote, scripts and all, shown
 * whole inside this one.
 *
 * Its scripts must never act as the person who is signed in. So the frame's sandbox lets
 * scripts run, and forms be sent, which sherd's "Go to" box needs and which gives a script
 * no more than its own requests do. Above all it has no `allow-same-origin`: with that, a
 * script in a report could read the hub as this person and take the sandbox off. The
 * text comes by `srcdoc`, set below without Angular's sanitizer, which would take the
 * scripts out; so the file is never opened as a page of the site.
 */
@Component({
  selector: 'r-report',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="card" [attr.aria-label]="heading()">
      <div class="hd">
        <h2>{{ heading() }}</h2>
        @if (page() !== null && canFill) {
          <button type="button" class="btn" (click)="fill()">Full screen</button>
        }
      </div>
      @if (page() !== null) {
        <iframe
          #frame sandbox="allow-scripts allow-forms" allow="fullscreen" referrerpolicy="no-referrer"
          [title]="heading() + ', drawn by the program’s own report'"></iframe>
      } @else if (problem(); as p) {
        <p class="note problem" role="alert">The report could not be loaded: {{ p }}. It is among the files below.</p>
      } @else {
        <p class="sub wait">Loading the report…</p>
      }
    </section>
  `,
  styles: `
    iframe, .wait { display: block; width: 100%; height: min(1000px, 92vh); min-height: 640px; border: 1px solid var(--line); border-radius: 6px; background: var(--panel); }
    .wait { margin: 0; padding: 20px; text-align: center; }
    .btn { margin-bottom: 8px; }
  `,
})
export class Report {
  readonly heading = input.required<string>();
  /** Reads the report's text, once, when the page has nearly been scrolled to it. */
  readonly read = input.required<() => Promise<string>>();

  private readonly tasks = inject(PendingTasks);
  private readonly frame = viewChild<ElementRef<HTMLIFrameElement>>('frame');
  private asked = false;

  protected readonly page = signal<string | null>(null);
  protected readonly problem = signal<string | null>(null);
  /** iPhones fill the screen with videos only. */
  protected readonly canFill = 'requestFullscreen' in HTMLElement.prototype;

  constructor() {
    effect(() => {
      const [page, frame] = [this.page(), this.frame()?.nativeElement];
      if (page !== null && frame) frame.srcdoc = page;
    });
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const destroyed = inject(DestroyRef);
    afterNextRender(() => {
      if (typeof IntersectionObserver === 'undefined') return this.load();
      const watch = new IntersectionObserver(
        (seen) => {
          if (!seen.some((s) => s.isIntersecting)) return;
          watch.disconnect();
          this.load();
        },
        { rootMargin: '600px' },
      );
      watch.observe(host);
      destroyed.onDestroy(() => watch.disconnect());
    });
  }

  protected fill(): void {
    void this.frame()?.nativeElement.requestFullscreen().catch(() => {});
  }

  private load(): void {
    if (this.asked) return;
    this.asked = true;
    void this.tasks.run(async () => {
      try {
        this.page.set(await this.read()());
      } catch (error) {
        this.problem.set(error instanceof Error ? error.message : String(error));
      }
    });
  }
}
