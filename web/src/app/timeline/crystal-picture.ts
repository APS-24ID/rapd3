import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';

import { type Picture, pictureFile } from '../api/client';
import { beamAt, scaleBar } from './timeline-data';

/**
 * A picture of a crystal, with where the beam goes through and a scale bar. Both are
 * placed as shares of the picture, so they are right at whatever size it is shown.
 */
@Component({
  selector: 'r-crystal-picture',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <span class="frame" [class.big]="big()" [style.aspect-ratio]="picture().width + ' / ' + picture().height">
      @if (failed()) {
        <span class="failed">The picture could not be read</span>
      } @else {
        <img [src]="file()" [alt]="alt()" [attr.width]="picture().width" [attr.height]="picture().height" [attr.loading]="big() ? 'eager' : 'lazy'" decoding="async" (error)="failed.set(true)" />
        @if (beam(); as b) {
          <svg class="beam" viewBox="-12 -12 24 24" aria-hidden="true" [style.left.%]="b.left" [style.top.%]="b.top">
            <path class="edge" d="M-11 0h6M5 0h6M0-11v6M0 5v6M5 0a5 5 0 1 1-10 0a5 5 0 1 1 10 0" />
            <path d="M-11 0h6M5 0h6M0-11v6M0 5v6M5 0a5 5 0 1 1-10 0a5 5 0 1 1 10 0" />
          </svg>
        }
        @if (bar(); as b) {
          <span class="bar" aria-hidden="true"><span class="um">{{ b.label }}</span></span>
          <span class="line" aria-hidden="true" [style.width.%]="b.percent"></span>
        }
      }
    </span>
  `,
  styles: `
    :host { display: block; }
    .frame { display: block; position: relative; width: 100%; background: #000; overflow: hidden; border-radius: 6px; }
    img { display: block; width: 100%; height: 100%; }
    .failed { position: absolute; inset: 0; display: grid; place-items: center; text-align: center; padding: 6px; color: #ddd; font-size: 12px; }
    .beam { position: absolute; width: 20px; height: 20px; transform: translate(-50%, -50%); fill: none; stroke: #ff453a; stroke-width: 1.5; }
    .edge { stroke: #000; stroke-width: 2.6; opacity: 0.4; }
    .line { position: absolute; left: 7px; bottom: 6px; height: 3px; background: #fff; box-shadow: 0 0 0 1px #000a; }
    .bar { position: absolute; left: 7px; bottom: 11px; }
    .um { font-size: 11px; line-height: 1.2; color: #fff; background: #000a; border-radius: 3px; padding: 0 4px; white-space: nowrap; }
    .big .beam { width: 56px; height: 56px; stroke-width: 0.8; }
    .big .edge { stroke-width: 1.6; }
    .big .line { left: 16px; bottom: 14px; height: 4px; }
    .big .bar { left: 16px; bottom: 23px; }
    .big .um { font-size: 14px; }
  `,
})
export class CrystalPicture {
  readonly picture = input.required<Picture>();
  readonly alt = input('');
  readonly big = input(false);

  protected readonly failed = signal(false);
  protected readonly file = computed(() => pictureFile(this.picture().picture_id));
  protected readonly beam = computed(() => beamAt(this.picture()));
  protected readonly bar = computed(() => scaleBar(this.picture()));
}
