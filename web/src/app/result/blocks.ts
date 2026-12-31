import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import type { Marks, Ring } from './marked-picture';
import { type Figure, Plot } from './plot';

/**
 * A pipeline's display blocks, each drawn by its type (rapd3-result-summary.md,
 * section 7; web design, 5.5). Blocks are presentation only: what a page needs to
 * know is in the summary. `image` blocks are drawn by `images.ts`, side by side; a
 * block of a type not known here shows its title and "cannot display this block", and
 * the page carries on.
 */

type Scalar = string | number | boolean | null;

interface Item {
  label: string;
  value: Scalar;
  unit?: string | null;
}

interface Column {
  label: string;
  unit?: string | null;
}

export type Block =
  | { type: 'keyvalue'; title: string; items: Item[] }
  | { type: 'table'; title: string; columns: Column[]; rows: Scalar[][] }
  | { type: 'plot'; title: string; figure: Figure }
  | { type: 'text'; title: string; text: string }
  | {
      type: 'image';
      title: string;
      role: string;
      label?: string | null;
      caption?: string | null;
      marks?: Marks[];
      rings?: Ring[];
    }
  | { type: string; title: string };

/** A cell as a figure: numbers to the digits they need, right-aligned by the table. */
export function cell(value: Scalar | undefined): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return String(value);
    if (Number.isInteger(value)) return value.toLocaleString();
    const a = Math.abs(value);
    const places = a >= 100 ? 1 : a >= 10 ? 2 : 3;
    return value.toFixed(Math.min(places, decimals(value)));
  }
  return String(value);
}

/** How many decimals a number was given with. */
const decimals = (v: number) => /\.(\d+)$/.exec(String(v))?.[1].length ?? 0;

/** A column of figures, all with the decimals the finest of them was given, three at most. */
export function column(values: (Scalar | undefined)[]): string[] {
  const places = Math.min(3, Math.max(0, ...values.map((v) => (typeof v === 'number' ? decimals(v) : 0))));
  return values.map((v) =>
    typeof v === 'number' && Number.isFinite(v) && places
      ? v.toLocaleString(undefined, { minimumFractionDigits: places, maximumFractionDigits: places })
      : cell(v),
  );
}

@Component({
  selector: 'r-block',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [Plot],
  template: `
    @let b = block();
    <section class="card" [attr.aria-label]="b.title">
      <h2>{{ b.title }}</h2>
      @switch (b.type) {
        @case ('keyvalue') {
          <dl class="kv">
            @for (item of keyvalue().items; track $index) {
              <dt>{{ item.label }}</dt>
              <dd>
                {{ cell(item.value) }}
                @if (item.unit) {
                  <span class="sub">{{ item.unit }}</span>
                }
              </dd>
            }
          </dl>
        }
        @case ('table') {
          <div class="tb">
            <table class="t">
              <thead>
                <tr>
                  @for (c of table().columns; track $index) {
                    <th scope="col" [class.n]="numeric()[$index]">
                      {{ c.label }}
                      @if (c.unit) {
                        <span class="unit">{{ c.unit }}</span>
                      }
                    </th>
                  }
                </tr>
              </thead>
              <tbody>
                @for (row of rows(); track $index) {
                  <tr>
                    @for (v of row; track $index) {
                      <td [class.n]="numeric()[$index]">{{ v }}</td>
                    }
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
        @case ('plot') {
          <r-plot [figure]="plot().figure" [label]="b.title" />
        }
        @case ('text') {
          <pre class="text">{{ textBlock().text }}</pre>
        }
        @case ('viewer3d') {
          <p class="sub">This page does not draw the model in its maps yet. Its model and map files are below, to open in Coot or another viewer.</p>
        }
        @default {
          <p class="sub">Cannot display this block: this page does not know the type “{{ b.type }}”.</p>
        }
      }
    </section>
  `,
  styles: `
    .unit { font-weight: 400; }
    .text { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; max-height: 420px; overflow: auto; }
  `,
})
export class BlockView {
  readonly block = input.required<Block>();

  protected readonly cell = cell;
  protected readonly keyvalue = computed(() => this.block() as Extract<Block, { type: 'keyvalue' }>);
  protected readonly table = computed(() => this.block() as Extract<Block, { type: 'table' }>);
  protected readonly plot = computed(() => this.block() as Extract<Block, { type: 'plot' }>);
  protected readonly textBlock = computed(() => this.block() as Extract<Block, { type: 'text' }>);
  protected readonly rows = computed(() => {
    const t = this.table();
    const columns = t.columns.map((_, i) => column(t.rows.map((r) => r[i])));
    return t.rows.map((_, n) => columns.map((c) => c[n]));
  });
  /** Columns whose every cell is a number or empty: right-aligned. */
  protected readonly numeric = computed(() => {
    const b = this.block();
    if (b.type !== 'table') return [];
    const t = b as Extract<Block, { type: 'table' }>;
    return t.columns.map((_, i) => t.rows.every((r) => r[i] === null || typeof r[i] === 'number'));
  });
}
