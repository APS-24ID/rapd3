import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';

import type { Block } from './blocks';
import type { ResultFiles } from './files';
import { MarkedPicture } from './marked-picture';

export type ImageBlock = Extract<Block, { type: 'image' }>;

/** The file an `image` block shows: the one of its role, or the `other` file of its label. */
export function imageFile(block: ImageBlock, files: ResultFiles | null): string | null {
  const found = files?.files.find((f) => f.role === block.role && (!block.label || f.label === block.label));
  return found ? files!.href(found.name) : null;
}

/** Pictures of a result side by side, each with its caption. */
@Component({
  selector: 'r-images',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MarkedPicture],
  template: `
    <section class="card" [attr.aria-label]="title()">
      <h2>{{ title() }}</h2>
      <div class="shots" [class.two]="marked()">
        @for (p of pictures(); track $index) {
          <figure>
            @if (p.src && !failed().has(p.src) && marked()) {
              <r-marked-picture [src]="p.src" [alt]="p.caption || p.title" [marks]="p.marks" [circles]="p.rings" (gone)="fail(p.src)" />
            } @else if (p.src && !failed().has(p.src)) {
              <img [src]="p.src" [alt]="p.caption || p.title" loading="lazy" (error)="fail(p.src)" />
            } @else {
              <p class="sub gone">This picture could not be read.</p>
            }
            @if (p.title !== title() || p.caption) {
              <figcaption class="sub">
                {{ p.title !== title() ? p.title : '' }}{{ p.title !== title() && p.caption ? ': ' : '' }}{{ p.caption }}
              </figcaption>
            }
          </figure>
        }
      </div>
      <ng-content />
    </section>
  `,
  styles: `
    .shots { display: grid; grid-template-columns: repeat(auto-fit, minmax(max(min(100%, 260px), (100% - 24px) / 3), 1fr)); gap: 12px; }
    .shots.two { grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); }
    figure { margin: 0; min-width: 0; }
    img { display: block; width: 100%; max-height: 80vh; object-fit: contain; border-radius: 6px; }
    figcaption { margin-top: 4px; }
    .gone { margin: 0; padding: 24px 12px; text-align: center; border: 1px dashed var(--line); border-radius: 6px; }
  `,
})
export class Images {
  readonly blocks = input.required<ImageBlock[]>();
  readonly files = input.required<ResultFiles | null>();
  /** What they are of; by default the one picture's title. */
  readonly heading = input<string>();

  protected readonly title = computed(
    () => this.heading() ?? (this.marked() ? 'Diffraction images' : this.blocks().length === 1 ? this.blocks()[0].title : 'Pictures'),
  );
  protected readonly pictures = computed(() =>
    this.blocks().map((b) => ({ title: b.title, caption: b.caption ?? '', src: imageFile(b, this.files()), marks: b.marks ?? [], rings: b.rings ?? [] })),
  );
  /** Pictures with marks to switch on and off, such as spots, are shown larger. */
  protected readonly marked = computed(() => this.blocks().some((b) => b.marks?.length || b.rings?.length));
  protected readonly failed = signal<ReadonlySet<string>>(new Set());

  protected fail(src: string): void {
    this.failed.update((s) => new Set(s).add(src));
  }
}
