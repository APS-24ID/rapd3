import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';

import type { Problem, SampleRow } from '../api/client';
import {
  type Block,
  COLUMNS,
  addProject,
  copyCells,
  emptyRows,
  fill,
  fillDown,
  nameRows,
  named,
  numbered,
  parseCells,
  pasteCells,
  said,
  setCell,
  swapRows,
} from './draft';
import type { Editor } from './editor';

interface Spot {
  r: number;
  c: number;
}

/**
 * A puck's positions as a table of inputs (sample sheet note, 7.1). It works by keys
 * alone: arrows and Enter go between cells, Shift with them marks a block, and what is
 * copied from Excel is pasted as cells.
 */
@Component({
  selector: 'r-puck-grid',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let rows = puck().samples;
    <div class="tools" role="group" aria-label="Fill the grid">
      <span class="sub">{{ range() }}:</span>
      <span class="tool">
        <input #pattern class="in" aria-label="Name pattern" placeholder="lyso_{{ '{' }}01{{ '}' }}" size="12" />
        <button type="button" class="btn" (click)="number(pattern.value)">Number names</button>
      </span>
      <span class="tool">
        <select #what class="in" aria-label="Field to fill">
          @for (c of columns.slice(1); track c.field) { <option [value]="c.field">{{ c.label }}</option> }
        </select>
        <input #value class="in" aria-label="Value to fill with" size="12" [attr.list]="listOf(what.value)" />
        <button type="button" class="btn" (click)="fillWith(what.value, value.value)">Fill</button>
      </span>
      <button type="button" class="btn" [disabled]="!many()" (click)="down()" title="Ctrl or ⌘ with D">Fill down</button>
      <button type="button" class="btn" (click)="empty()">Empty {{ here() }}</button>
      <span class="tool">
        <button type="button" class="btn" (click)="swap(+other.value)">Swap {{ puck().samples[from().r]?.position ?? '–' }} with</button>
        <select #other class="in" aria-label="Position to swap with">
          @for (row of rows; track $index) { <option [value]="$index">{{ row.position ?? '–' }}</option> }
        </select>
      </span>
      <button type="button" class="btn" [disabled]="!editor().canUndo()" (click)="editor().undo()" title="Ctrl or ⌘ with Z">Undo</button>
    </div>
    @if (told(); as t) { <p class="note" role="status">{{ t }}</p> }
    <div class="tb" (copy)="copy($event)" (cut)="cut($event)" (paste)="paste($event)">
      <table class="grid" [attr.aria-label]="'Samples of ' + (name() || 'the puck')">
        <thead>
          <tr>
            <th scope="col" class="n">#</th>
            @for (c of columns; track c.field) { <th scope="col">{{ c.label }}</th> }
          </tr>
        </thead>
        <tbody>
          @for (row of rows; track $index; let r = $index) {
            @let wrong = problems().get(r) ?? [];
            <tr [class.none]="!isNamed(row)">
              <th scope="row" class="n">{{ row.position ?? '–' }}</th>
              @for (c of columns; track c.field; let i = $index) {
                @let kept = editor().locked(row, c.field);
                <td [attr.data-label]="c.label" [class.on]="marked(r, i)" [class.wide]="i > 5">
                  <input
                    autocomplete="off"
                    spellcheck="false"
                    [attr.data-at]="r + '-' + i"
                    [attr.aria-label]="c.label + ', position ' + (row.position ?? 'not given')"
                    [attr.aria-invalid]="levelOf(wrong, c.field) === 'error' ? 'true' : null"
                    [attr.aria-describedby]="levelOf(wrong, c.field) ? id(r) : null"
                    [class.warned]="levelOf(wrong, c.field) === 'warning'"
                    [attr.list]="listOf(c.field)"
                    [readOnly]="kept"
                    [title]="kept ? 'kept by ' + editor().keeper(row) : ''"
                    [value]="text(row, c.field)"
                    (input)="type(r, c.field, $any($event.target).value)"
                    (mousedown)="press($event, r, i)"
                    (focus)="enter(r, i)"
                    (keydown)="key($event, r, i)"
                  />
                </td>
              }
            </tr>
            @if (wrong.length) {
              <tr class="why">
                <td></td>
                <td [attr.colspan]="columns.length" [id]="id(r)">
                  @for (p of wrong; track $index) {
                    <div [class]="p.level === 'error' ? 'bad' : 'warn'">
                      {{ label(p) }}{{ p.message }}
                      @if (p.suggest; as s) {
                        <button type="button" class="btn small" (click)="use(r, p.field!, s)">Use {{ s }}</button>
                      }
                      @if (p.field === 'project_name' && p.read && !known(p.read)) {
                        <button type="button" class="btn small" (click)="newProject(p.read)">New project {{ p.read }}</button>
                      }
                    </div>
                  }
                </td>
              </tr>
            }
          }
        </tbody>
      </table>
      <datalist [id]="lists + 'project_name'">
        @for (p of editor().projects(); track p) { <option [value]="p"></option> }
      </datalist>
      <datalist [id]="lists + 'experiment_mode'">
        @for (m of editor().now()?.choices?.['experiment_mode'] ?? []; track m) { <option [value]="m"></option> }
      </datalist>
    </div>
    <p class="sub keys">
      Paste cells from Excel anywhere. Shift with an arrow or a click marks a block; Alt with ↑ or ↓ moves a sample.
    </p>
  `,
  styles: `
    .tools { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; margin-bottom: 10px; }
    .tool { display: inline-flex; gap: 4px; }
    .small { min-height: 0; padding: 1px 8px; font-size: 12px; margin-left: 6px; }
    .grid { width: 100%; min-width: 900px; border-collapse: collapse; font-size: 13px; }
    .grid th { color: var(--mute); font-size: 12px; font-weight: 600; text-align: left; padding: 5px 6px; }
    .grid th.n { text-align: right; width: 30px; }
    .grid td { border: 1px solid var(--line); padding: 0; }
    .grid td input { width: 100%; min-width: 0; border: 0; background: transparent; color: var(--ink); font: inherit; padding: 6px; }
    .grid td input:focus { outline: 2px solid var(--link); outline-offset: -2px; }
    .grid td input[readonly] { color: var(--mute); }
    .grid td input[aria-invalid] { box-shadow: inset 0 0 0 2px var(--bad); }
    .grid td input.warned { box-shadow: inset 0 0 0 1px var(--warn); }
    .grid td.on { background: var(--part); }
    .grid .why td { border: 0; padding: 3px 6px 7px; font-size: 12px; }
    .keys { font-size: 12px; margin: 8px 0 0; }
    @media (max-width: 640px) {
      .keys { display: none; }
      .grid { min-width: 0; }
      .grid thead { display: none; }
      .grid, .grid tbody, .grid tr, .grid td, .grid th { display: block; }
      .grid tr:not(.why) { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; border-top: 1px solid var(--line); padding: 10px 0; }
      .grid th.n { grid-column: 1 / -1; width: auto; text-align: left; font-size: 14px; }
      .grid th.n::before { content: 'Position '; }
      .grid td[data-label]::before { content: attr(data-label); display: block; font-size: 11px; color: var(--mute); padding: 3px 6px 0; }
      .grid td.wide { grid-column: 1 / -1; }
      .grid .why td:empty { display: none; }
    }
  `,
})
export class PuckGrid {
  readonly editor = input.required<Editor>();
  /** Which puck of the draft. */
  readonly index = input(0);

  private readonly host: HTMLElement = inject(ElementRef).nativeElement;
  private readonly injector = inject(Injector);
  protected readonly columns = COLUMNS;
  protected readonly lists = `grid${++grids}-`;
  protected readonly text = (row: SampleRow, field: string) => said(row.values[field]);
  protected readonly isNamed = named;
  protected readonly puck = computed(() => this.editor().draft().pucks[this.index()]);
  protected readonly name = computed(() => said(this.puck().name));
  protected readonly told = signal<string | null>(null);

  /** The block from where marking began to where it is; `from` has the focus. */
  protected readonly from = signal<Spot>({ r: 0, c: 0 });
  private readonly to = signal<Spot>({ r: 0, c: 0 });
  private typing = false;
  protected readonly block = computed<Block>(() => {
    const [a, b] = [this.from(), this.to()];
    return {
      top: Math.min(a.r, b.r),
      bottom: Math.max(a.r, b.r),
      left: Math.min(a.c, b.c),
      right: Math.max(a.c, b.c),
    };
  });
  protected readonly many = computed(() => {
    const b = this.block();
    return b.top !== b.bottom || b.left !== b.right;
  });
  /** The rows the tools work on: those marked, or with none marked, all. */
  private readonly rows = computed(() => {
    const b = this.block();
    return b.top === b.bottom ? { top: 0, bottom: this.puck().samples.length - 1 } : b;
  });
  protected readonly range = computed(() => {
    const { samples } = this.puck();
    const { top, bottom } = this.rows();
    return `Positions ${samples[top]?.position ?? '–'} to ${samples[bottom]?.position ?? '–'}`;
  });
  /** The positions that would be emptied. */
  protected readonly here = computed(() => {
    const { top, bottom } = this.block();
    const at = (r: number) => this.puck().samples[r]?.position ?? '–';
    return top === bottom ? at(top) : `${at(top)}–${at(bottom)}`;
  });

  /** What is wrong with each row, by its place in the grid; notes are for the review. */
  protected readonly problems = computed(() => {
    const out = new Map<number, Problem[]>();
    for (const p of this.editor().plan()?.problems ?? []) {
      const [kind, puck, row] = p.where.split('/');
      if (kind !== 'pucks' || +puck !== this.index() || row === undefined) continue;
      if (p.level !== 'note') out.set(+row, [...(out.get(+row) ?? []), p]);
    }
    return out;
  });

  constructor() {
    effect(() => {
      const target = this.editor().target();
      const [kind, puck, row] = target?.where.split('/') ?? [];
      if (!target || kind !== 'pucks' || +puck !== this.index()) return;
      this.editor().target.set(null);
      const c = COLUMNS.findIndex((k) => k.field === target.field);
      this.go(+(row ?? 0), Math.max(0, c));
    });
  }

  protected id(r: number): string {
    return `${this.lists}why-${r}`;
  }

  protected levelOf(wrong: Problem[], field: string): string | undefined {
    const levels = wrong.filter((p) => p.field === field).map((p) => p.level);
    return levels.includes('error') ? 'error' : levels[0];
  }

  protected label(p: Problem): string {
    const column = COLUMNS.find((c) => c.field === p.field);
    return column ? `${column.label}: ` : '';
  }

  protected listOf(field: string): string | null {
    return field === 'project_name' || field === 'experiment_mode' ? this.lists + field : null;
  }

  protected known(project: string): boolean {
    return this.editor().projects().includes(project);
  }

  protected marked(r: number, c: number): boolean {
    const b = this.block();
    return this.many() && r >= b.top && r <= b.bottom && c >= b.left && c <= b.right;
  }

  // Moving about

  /** Puts the cursor in a cell, once it is on the page. */
  private go(r: number, c: number): void {
    afterNextRender(
      () => {
        const cell = this.host.querySelector<HTMLInputElement>(`[data-at="${r}-${c}"]`);
        cell?.focus();
        cell?.select();
        cell?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
      },
      { injector: this.injector },
    );
    this.enter(r, c);
  }

  protected enter(r: number, c: number): void {
    this.typing = false;
    this.editor().settle();
    this.from.set({ r, c });
    this.to.set({ r, c });
  }

  protected press(e: MouseEvent, r: number, c: number): void {
    if (e.shiftKey) {
      e.preventDefault();
      this.to.set({ r, c });
    } else {
      this.to.set(this.from());
    }
  }

  private move(r: number, c: number): void {
    const inside = r >= 0 && r < this.puck().samples.length && c >= 0 && c < COLUMNS.length;
    if (inside) this.go(r, c);
  }

  private mark(rows: number, columns: number): void {
    const { r, c } = this.to();
    this.to.set({
      r: Math.min(Math.max(r + rows, 0), this.puck().samples.length - 1),
      c: Math.min(Math.max(c + columns, 0), COLUMNS.length - 1),
    });
  }

  protected key(e: KeyboardEvent, r: number, c: number): void {
    if (e.isComposing) return;
    const cell = e.target as HTMLInputElement;
    const command = e.ctrlKey || e.metaKey;
    const vertical = e.key === 'ArrowUp' ? -1 : e.key === 'ArrowDown' ? 1 : 0;
    const across = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0;
    const act = (what: () => void) => {
      e.preventDefault();
      what();
    };
    if (command && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z') {
      act(() => this.editor().undo());
    } else if (command && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'd') {
      act(() => this.down());
    } else if (command) {
      return;
    } else if (vertical && e.altKey) {
      act(() => this.exchange(r, r + vertical, c));
    } else if (vertical && e.shiftKey) {
      act(() => this.mark(vertical, 0));
    } else if (across && e.shiftKey && this.many()) {
      act(() => this.mark(0, across));
    } else if (vertical) {
      // While typing, the arrows are for the list of projects or modes
      if (!(this.typing && cell.hasAttribute('list'))) act(() => this.move(r + vertical, c));
    } else if (across && !e.altKey) {
      const [start, end, length] = [cell.selectionStart, cell.selectionEnd, cell.value.length];
      const all = start === 0 && end === length;
      const edge = across < 0 ? start === 0 && end === 0 : start === length && end === length;
      if (all || edge) act(() => this.move(r, c + across));
    } else if (e.key === 'Enter') {
      act(() => this.move(r + (e.shiftKey ? -1 : 1), c));
    } else if ((e.key === 'Delete' || e.key === 'Backspace') && this.many()) {
      act(() => this.clear());
    } else if (e.key === 'Escape') {
      this.to.set(this.from());
    }
  }

  // Changing

  protected type(r: number, field: string, value: string): void {
    this.typing = true;
    this.to.set(this.from());
    this.editor().edit((d) => setCell(d, this.index(), r, field, value), `${r}/${field}`);
  }

  protected use(r: number, field: string, value: string): void {
    this.editor().edit((d) => setCell(d, this.index(), r, field, value));
  }

  protected newProject(name: string): void {
    this.editor().edit((d) => addProject(d, name));
  }

  private clear(): void {
    const locked = this.editor().locked;
    this.editor().edit((d) => pasteCells(d, this.index(), this.block(), [['']], locked));
  }

  protected down(): void {
    if (!this.many()) return;
    this.editor().edit((d) => fillDown(d, this.index(), this.block(), this.editor().locked));
  }

  protected number(pattern: string): void {
    if (numbered(pattern, 0) === null) {
      this.told.set('Put the first number in braces where it goes in the name, such as lyso_{01}.');
      return;
    }
    const { top, bottom } = this.rows();
    // Only rows someone marked are renamed: with none marked, names go where there is none
    const unnamed = this.block().top === this.block().bottom;
    const full = unnamed && this.puck().samples.every(named);
    this.told.set(full ? 'Every position has a name. Mark the rows to name again.' : null);
    if (full) return;
    this.editor().edit((d) =>
      nameRows(d, this.index(), top, bottom, pattern.trim(), this.editor().locked, unnamed),
    );
  }

  protected fillWith(field: string, value: string): void {
    const { top, bottom } = this.rows();
    if (!this.puck().samples.slice(top, bottom + 1).some(named)) {
      this.told.set('Only positions with a sample are filled, and these have none yet.');
      return;
    }
    this.told.set(null);
    this.editor().edit((d) => fill(d, this.index(), top, bottom, field, value.trim(), this.editor().locked));
  }

  /** Empties the marked rows, or the one the cursor is in: never all by mistake. */
  protected empty(): void {
    const { top, bottom } = this.block();
    this.editor().edit((d) => emptyRows(d, this.index(), top, bottom));
  }

  protected swap(other: number): void {
    this.exchange(this.from().r, other, this.from().c);
  }

  private exchange(a: number, b: number, c: number): void {
    if (b < 0 || b >= this.puck().samples.length) return;
    this.editor().edit((d) => swapRows(d, this.index(), a, b));
    this.go(b, c);
  }

  // The clipboard

  protected copy(e: ClipboardEvent): void {
    if (!this.many()) return; // one cell's own text is the browser's to copy
    e.preventDefault();
    e.clipboardData?.setData('text/plain', copyCells(this.puck(), this.block()));
  }

  protected cut(e: ClipboardEvent): void {
    if (!this.many()) return;
    this.copy(e);
    this.clear();
  }

  protected paste(e: ClipboardEvent): void {
    const cells = parseCells(e.clipboardData?.getData('text/plain') ?? '');
    const several = cells.length > 1 || cells[0].length > 1;
    if (!several && !this.many()) return;
    e.preventDefault();
    const { top, left } = this.block();
    const over = top + cells.length - this.puck().samples.length;
    const wide = left + Math.max(...cells.map((r) => r.length)) - COLUMNS.length;
    this.told.set(
      over > 0 || wide > 0
        ? `Some of what was pasted is beyond the grid and was left out: ${[
            over > 0 ? `${over} rows` : '',
            wide > 0 ? `${wide} columns` : '',
          ].filter(Boolean).join(' and ')}.`
        : null,
    );
    this.editor().edit((d) => pasteCells(d, this.index(), this.block(), cells, this.editor().locked));
  }
}

let grids = 0;
