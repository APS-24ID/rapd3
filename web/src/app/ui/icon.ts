import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

/** Each icon as one path on a 24 by 24 grid, drawn as an outline. */
const PATHS = {
  /** A list. */
  jobs: 'M9 6h12M9 12h12M9 18h12M4 6h.01M4 12h.01M4 18h.01',
  /** Two machines in a rack. */
  machines: 'M3 4h18v7H3zM3 13h18v7H3zM7 7.5h.01M7 16.5h.01',
  /** A processor. */
  workers: 'M6 6h12v12H6zM10 10h4v4h-4zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4',
  /** A centre joined to what is around it. */
  hub:
    'M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6M5 3a2 2 0 1 0 0 4a2 2 0 1 0 0-4M19 3a2 2 0 1 0 0 4a2 2 0 1 0 0-4' +
    'M5 17a2 2 0 1 0 0 4a2 2 0 1 0 0-4M19 17a2 2 0 1 0 0 4a2 2 0 1 0 0-4' +
    'M6.4 6.4l3.5 3.5M17.6 6.4l-3.5 3.5M6.4 17.6l3.5-3.5M17.6 17.6l-3.5-3.5',
  /** A paper plane. */
  sender: 'M21 3L10 14M21 3l-7 18-4-7-7-4z',
  /** An arrow out of a box. */
  outlet: 'M14 4H4v16h10M9 12h12M17 8l4 4-4 4',
  /** A drum. */
  database: 'M12 3c-4.4 0-8 1.3-8 3s3.6 3 8 3 8-1.3 8-3-3.6-3-8-3M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
  /** An envelope. */
  messages: 'M3 5h18v14H3zM3 7l9 6 9-6',
  /** A box: any other service. */
  service: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9',
} as const;

export type IconName = keyof typeof PATHS;

/** A small icon beside a name, in the text's colour. Not read out: the name says it. */
@Component({
  selector: 'r-icon',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path [attr.d]="path()" /></svg>`,
  styles: `
    :host { display: inline-block; width: 1.15em; height: 1.15em; margin-right: 7px; vertical-align: -0.2em; }
    svg { display: block; width: 100%; height: 100%; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  `,
})
export class Icon {
  readonly name = input.required<IconName>();
  protected readonly path = computed(() => PATHS[this.name()]);
}
