import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';

import type { Item, Plan, Problem } from '../api/client';
import { choose, keep, labelOf, said, setPuck, tally, tallySaid, toSave, valueSaid } from './draft';
import type { Editor } from './editor';

/** What saving a draft would do, what is wrong with it, and what to choose (note, 7.2). */
@Component({
  selector: 'r-review',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (editor().error(); as e) { <p class="note bad" role="alert">{{ e }}</p> }
    @if (editor().plan(); as plan) {
      @if (full()) {
        <dl class="kv">
          <dt>Projects</dt><dd>{{ said(plan, 'project') }}</dd>
          <dt>Samples</dt><dd>{{ said(plan, 'sample') }}</dd>
        </dl>
      }
      @if (listed().length) {
        <h3>{{ plan.errors ? plan.errors + (plan.errors === 1 ? ' problem' : ' problems') : 'To know' }}</h3>
        <ul class="plain">
          @for (p of listed(); track $index) {
            <li>
              <span [class]="p.level === 'error' ? 'bad' : p.level === 'warning' ? 'warn' : 'sub'">{{ p.level }}</span>
              <b>{{ place(p) }}</b>
              {{ p.field ? label(p.field) + ': ' : '' }}{{ p.message }}
              @if (p.both; as both) {
                <span class="pick">
                  <button type="button" class="btn small" (click)="take(p, 'mine')">Use {{ both[1] }}</button>
                  <button type="button" class="btn small" (click)="take(p, 'theirs')">Keep {{ both[0] }}</button>
                </span>
              } @else if (p.where !== 'sheet') {
                <button type="button" class="btn small" [attr.aria-label]="'Go to ' + place(p)" (click)="go.emit(p)">Go to it</button>
              }
            </li>
          }
        </ul>
      }
      @if (refilled().length || leaving(plan).length) {
        <h3>Please check</h3>
        @for (p of refilled(); track p.where) {
          <fieldset>
            <legend>
              {{ p.name }} is already here, with {{ p.present }} {{ p.present === 1 ? 'sample' : 'samples' }}@if (p.with_data) {, {{ p.with_data }} of them with data}. This is
            </legend>
            <label><input type="radio" [name]="p.where + id" [checked]="p.filling === 'same'" (change)="filling(p.where, 'same')" /> a correction of the samples that are here</label>
            <label><input type="radio" [name]="p.where + id" [checked]="p.filling === 'new'" (change)="filling(p.where, 'new')" /> a new filling of the puck: the samples here are kept, but no longer current</label>
          </fieldset>
        }
        @for (i of leaving(plan); track i.id) {
          <p class="leaves">
            {{ i.name }} will be {{ i.action === 'retire' ? 'retired: its position is now empty' : 'set aside, as of an earlier filling' }}.
            @if (i.action === 'retire') { <button type="button" class="btn small" (click)="keepIt(i)">Keep it</button> }
          </p>
        }
      }
      @if (made(plan).length || changes(plan).length) {
        <h3>What will change</h3>
        @if (made(plan); as all) {
          @if (all.length) { <p class="new">New: {{ names(all) }}</p> }
        }
        @if (changes(plan).length) {
          <div class="tb">
            <table class="t">
              <thead><tr><th scope="col">Record</th><th scope="col">Field</th><th scope="col">Now</th><th scope="col">Then</th></tr></thead>
              <tbody>
                @for (c of changes(plan); track $index) {
                  <tr><td>{{ c.name }}</td><td>{{ label(c.field) }}</td><td class="v">{{ c.before }}</td><td class="v">{{ c.after }}</td></tr>
                }
              </tbody>
            </table>
          </div>
        }
      }
    }
    @if (editor().plan()?.waiting; as n) {
      <p class="note">{{ n }} earlier {{ n === 1 ? 'change waits' : 'changes wait' }} for {{ editor().plan()?.system }}. This can be saved once {{ n === 1 ? 'it is' : 'they are' }} answered or withdrawn, on the group’s samples page. <button type="button" class="btn small" (click)="editor().check()">Look again</button></p>
    }
    <div class="save">
      <span class="sub" role="status">{{ state() }}</span>
      <ng-content />
      @if (count(); as n) {
        <button type="button" class="btn main" [disabled]="!ready()" (click)="save.emit(leaves() > 0)">
          Save {{ n }}{{ n === 1 ? ' record' : ' records' }}{{ leaves() ? ', leaving out ' + leaves() : '' }}
        </button>
      }
    </div>
  `,
  styles: `
    .plain li { padding: 5px 0; border-bottom: 1px solid var(--soft); overflow-wrap: anywhere; }
    li > span, li > b { margin-right: 6px; }
    .small { min-height: 0; padding: 1px 8px; font-size: 12px; }
    fieldset { border: 0; margin: 0 0 8px; padding: 0; } legend { padding: 0 0 4px; }
    fieldset label { display: block; padding: 3px 0; }
    .leaves { margin: 4px 0; } .new, .v { overflow-wrap: anywhere; }
    .save { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: flex-end; margin-top: 14px; }
    .save .sub { margin-right: auto; }
  `,
})
export class Review {
  readonly editor = input.required<Editor>();
  /** Whether to give the counts and the notes, as for a sheet that was not typed here. */
  readonly full = input(false);
  readonly go = output<Problem>();
  /** Asks to save; true to leave out the rows with problems. */
  readonly save = output<boolean>();

  protected readonly id = ++reviews;
  protected readonly label = labelOf;

  protected readonly listed = computed(() => {
    const order = { error: 0, warning: 1, note: 2 };
    const all = this.editor().plan()?.problems ?? [];
    return all
      .filter((p) => this.full() || p.level !== 'note')
      .sort((a, b) => order[a.level] - order[b.level]);
  });
  protected readonly refilled = computed(() =>
    (this.editor().plan()?.pucks ?? []).filter((p) => p.present > 0),
  );
  protected readonly count = computed(() => {
    const plan = this.editor().plan();
    return plan ? toSave(plan) : 0;
  });
  protected readonly leaves = computed(() => {
    const plan = this.editor().plan();
    return plan?.errors ? Math.max(plan.left_out, 1) : 0;
  });
  protected readonly ready = computed(
    () => this.editor().checked() && !this.editor().saving() && !this.editor().plan()?.waiting,
  );
  protected readonly state = computed(() => {
    const asking = this.editor().asking();
    if (asking) return `Waiting for ${asking}…`;
    if (this.editor().saving()) return 'Saving…';
    if (this.editor().error()) return '';
    if (!this.editor().checked()) return 'Checking…';
    if (this.count()) return '';
    return this.leaves() ? 'Nothing can be saved until a problem is corrected.' : 'Nothing to save.';
  });

  protected said(plan: Plan, kind: Item['kind']): string {
    return tallySaid(tally(plan, kind));
  }

  protected made(plan: Plan): Item[] {
    return plan.items.filter((i) => i.action === 'create');
  }

  protected leaving(plan: Plan): Item[] {
    return plan.items.filter((i) => i.action === 'retire' || i.action === 'set_aside');
  }

  protected names(items: Item[]): string {
    return items.map((i) => i.name).join(', ');
  }

  protected changes(plan: Plan): { name: string; field: string; before: string; after: string }[] {
    const draft = this.editor().draft();
    return plan.items
      .filter((i) => i.action === 'change')
      .flatMap((i) =>
        Object.entries(i.changes ?? {}).map(([field, [before, after]]) => ({
          name: i.name,
          field,
          before: valueSaid(field, before, plan, draft),
          after: valueSaid(field, after, plan, draft),
        })),
      );
  }

  /** Where a problem is: its cell in the sheet, or its place in words. */
  protected place(p: Problem): string {
    if (p.tab && p.cell) return `${p.tab}!${p.cell}`;
    const [kind, i, k] = p.where.split('/');
    const draft = this.editor().draft();
    if (kind === 'projects') {
      return said(draft.projects[+i]?.values['project_name']) || 'project with no name';
    }
    if (kind !== 'pucks') return 'the sheet';
    const puck = draft.pucks[+i];
    const name = said(puck?.name) || puck?.tab || 'puck';
    return k === undefined ? name : `${name}, ${puck?.samples[+k]?.position ?? 'no position'}`;
  }

  protected take(p: Problem, whose: 'mine' | 'theirs'): void {
    this.editor().edit((d) => choose(d, p.where, p.field!, whose));
  }

  protected filling(where: string, filling: 'same' | 'new'): void {
    this.editor().edit((d) => setPuck(d, +where.split('/')[1], { filling }));
  }

  protected keepIt(i: Item): void {
    this.editor().edit((d) => keep(d, i.id!));
  }
}

let reviews = 0;
