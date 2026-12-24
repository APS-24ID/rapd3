import { ChangeDetectionStrategy, Component, computed, effect, inject, input, signal, viewChild } from '@angular/core';

import type { Picture } from '../api/client';
import { HUB } from '../hub';
import { CrystalPicture } from './crystal-picture';
import { PictureDialog } from './picture-dialog';
import { stoodAt } from './timeline-data';

/** The crystal as it was before a dataset was collected; nothing if no picture came. */
@Component({
  selector: 'r-dataset-pictures',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [CrystalPicture, PictureDialog],
  template: `
    @if (pictures().length) {
      <section class="card" aria-label="The crystal">
        <h2>The crystal</h2>
        <div class="all">
          @for (p of pictures(); track p.picture_id) {
            <button type="button" [attr.aria-label]="'Enlarge the picture taken before collection, at ' + stood(p)" (click)="dialog().open(p.picture_id)">
              <r-crystal-picture [picture]="p" />
              <span class="sub">{{ stood(p) }}</span>
            </button>
          }
        </div>
        <r-picture-dialog [pictures]="shown()" />
      </section>
    }
  `,
  styles: `
    .all { display: flex; flex-wrap: wrap; gap: 14px; }
    button { all: unset; width: 220px; cursor: zoom-in; border-radius: 6px; font-size: 13px; }
    button:focus-visible { outline: 3px solid var(--link); outline-offset: 2px; }
  `,
})
export class DatasetPictures {
  readonly datasetId = input.required<string>();
  /** What the dataset is called. */
  readonly called = input('');
  /** The dataset's state: read again when it changes, since a picture may come after it. */
  readonly state = input('');

  private readonly hub = inject(HUB);
  protected readonly dialog = viewChild.required(PictureDialog);
  protected readonly pictures = signal<Picture[]>([]);
  protected readonly shown = computed(() =>
    this.pictures().map((picture) => ({
      picture,
      title: 'The crystal',
      called: this.called(),
      datasetId: null,
    })),
  );
  protected readonly stood = stoodAt;

  constructor() {
    effect((onCleanup) => {
      const id = this.datasetId();
      this.state();
      let wanted = true;
      onCleanup(() => (wanted = false));
      // Beside the page's own reads: without it, the page is still whole
      this.hub.datasetPictures(id).then(
        (got) => wanted && this.pictures.set(got),
        () => wanted && this.pictures.set([]),
      );
    });
  }
}
