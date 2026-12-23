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
} from '@angular/core';

import type { Problem } from '../api/client';
import { said, setProject } from './draft';
import type { Editor } from './editor';

interface Field {
  field: string;
  label: string;
  help?: string;
  as?: 'choice' | 'long';
}

const FOR_COLLECTING: Field[] = [
  { field: 'project_name', label: 'Name' },
  { field: 'collection_type', label: 'Collection', as: 'choice' },
  { field: 'collection_strategy', label: 'Strategy', as: 'choice' },
  { field: 'collection_energy', label: 'Energy, eV', help: '6000 to 20000' },
  { field: 'element', label: 'Anomalous scatterer', help: 'such as Se' },
  { field: 'min_res', label: 'Minimum resolution, Å', help: 'the poorest worth collecting' },
  {
    field: 'required_res',
    label: 'Resolution wanted, Å',
    help: 'once a sample reaches it, the rest are skipped',
  },
];
const FOR_PROCESSING: Field[] = [
  { field: 'structure_solution_type', label: 'Structure solution', as: 'choice' },
  { field: 'spacegroup', label: 'Space group' },
  { field: 'ligand', label: 'Ligand', help: 'its code in the PDB' },
  { field: 'pdbs', label: 'PDB codes', help: 'commas between' },
];
const LONG: Field[] = [
  { field: 'protein_seq', label: 'Sequence', as: 'long', help: 'one letter codes; a comma between chains' },
  { field: 'comments', label: 'Comments', as: 'long' },
];
const CELL = ['a', 'b', 'c', 'alpha', 'beta', 'gamma'].map((k) => ({
  field: `unit_cell.${k}`,
  label: { alpha: 'α', beta: 'β', gamma: 'γ' }[k] ?? k,
}));

/** One project of a draft, in the sheet's two parts (sample sheet note, section 7). */
@Component({
  selector: 'r-project-form',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let row = project();
    @for (p of loose(); track $index) {
      <p [class]="p.level === 'error' ? 'bad' : p.level === 'warning' ? 'warn' : 'sub'">{{ p.message }}</p>
    }
    @for (part of parts; track part.name) {
      <fieldset>
        <legend>{{ part.name }}</legend>
        <div class="fields">
          @for (f of part.fields; track f.field) {
            @let kept = editor().locked(row, f.field);
            @let wrong = problems().get(f.field) ?? [];
            <label [class.long]="f.as === 'long'">
              <span>{{ f.label }}@if (f.help) { <small class="sub"> {{ f.help }}</small> }</span>
              @switch (f.as) {
                @case ('choice') {
                  <select class="in" [attr.data-field]="f.field" [disabled]="kept" [attr.aria-invalid]="bad(wrong)" (change)="set(f.field, $any($event.target).value)">
                    <option value="" [selected]="!text(f.field)"></option>
                    @for (o of options(f.field); track o) { <option [value]="o" [selected]="o === text(f.field)">{{ o }}</option> }
                  </select>
                }
                @case ('long') {
                  <textarea class="in" rows="3" spellcheck="false" [attr.data-field]="f.field" [readOnly]="kept" [attr.aria-invalid]="bad(wrong)" [value]="text(f.field)" (input)="set(f.field, $any($event.target).value)" (focus)="editor().settle()"></textarea>
                }
                @default {
                  <input class="in" autocomplete="off" spellcheck="false" [attr.data-field]="f.field" [attr.list]="f.field === 'spacegroup' ? lists : null" [readOnly]="kept" [attr.aria-invalid]="bad(wrong)" [value]="text(f.field)" (input)="set(f.field, $any($event.target).value)" (focus)="editor().settle()" />
                }
              }
              @if (kept) { <small class="sub">kept by {{ editor().keeper(row) }}</small> }
              @for (p of wrong; track $index) {
                <small [class]="p.level === 'error' ? 'bad' : p.level === 'warning' ? 'warn' : 'sub'">{{ p.message }}</small>
              }
            </label>
          }
          @if (part.cell) {
            <div class="long" role="group" aria-label="Unit cell">
              <span>Unit cell <small class="sub">Å and degrees; angles the space group fixes may be left blank</small></span>
              <div class="cell">
                @for (c of cell; track c.field) {
                  <label>
                    <small class="sub">{{ c.label }}</small>
                    <input class="in" inputmode="decimal" autocomplete="off" [attr.data-field]="c.field" [readOnly]="editor().locked(row, c.field)" [attr.aria-invalid]="bad(problems().get(c.field) ?? [])" [value]="text(c.field)" (input)="set(c.field, $any($event.target).value)" (focus)="editor().settle()" />
                  </label>
                }
              </div>
              @for (p of ofCell(); track $index) {
                <small [class]="p.level === 'error' ? 'bad' : p.level === 'warning' ? 'warn' : 'sub'">{{ p.message }}</small>
              }
            </div>
          }
        </div>
      </fieldset>
    }
    <datalist [id]="lists">
      @for (g of editor().now()?.choices?.['spacegroup'] ?? []; track g) { <option [value]="g"></option> }
    </datalist>
  `,
  styles: `
    fieldset { border: 0; border-top: 1px solid var(--line); margin: 12px 0 0; padding: 10px 0 0; min-width: 0; }
    legend { font-size: 12px; font-weight: 600; color: var(--mute); padding: 0 8px 0 0; }
    .fields { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 210px), 1fr)); gap: 12px 16px; align-items: start; }
    .long { grid-column: 1 / -1; }
    label > span, .long > span { display: block; font-size: 13px; margin-bottom: 3px; }
    label .in { width: 100%; }
    label > small { display: block; margin-top: 2px; }
    .cell { display: grid; grid-template-columns: repeat(auto-fit, minmax(80px, 1fr)); gap: 8px; }
  `,
})
export class ProjectForm {
  readonly editor = input.required<Editor>();
  /** Which project of the draft. */
  readonly index = input(0);

  private readonly host: HTMLElement = inject(ElementRef).nativeElement;
  private readonly injector = inject(Injector);
  protected readonly lists = `spacegroups${++forms}`;
  protected readonly cell = CELL;
  protected readonly parts = [
    { name: 'For collecting', fields: FOR_COLLECTING, cell: false },
    { name: 'For processing', fields: FOR_PROCESSING, cell: true },
    { name: 'Notes', fields: LONG, cell: false },
  ];
  protected readonly project = computed(() => this.editor().draft().projects[this.index()]);
  protected readonly problems = computed(() => {
    const out = new Map<string, Problem[]>();
    for (const p of this.editor().plan()?.problems ?? []) {
      if (p.where !== `projects/${this.index()}`) continue;
      const field = p.field ?? '';
      out.set(field, [...(out.get(field) ?? []), p]);
    }
    return out;
  });
  /** Problems that are of no one field here. */
  protected readonly loose = computed(() => this.problems().get('') ?? []);
  protected readonly ofCell = computed(() =>
    ['unit_cell', ...CELL.map((c) => c.field)].flatMap((f) => this.problems().get(f) ?? []),
  );

  constructor() {
    effect(() => {
      const target = this.editor().target();
      if (target?.where !== `projects/${this.index()}`) return;
      this.editor().target.set(null);
      const field = target.field ?? 'project_name';
      afterNextRender(
        () => this.host.querySelector<HTMLElement>(`[data-field="${field}"]`)?.focus(),
        { injector: this.injector },
      );
    });
  }

  protected text(field: string): string {
    return said(this.project().values[field]);
  }

  /** What may be chosen, and what is there if it is none of these. */
  protected options(field: string): string[] {
    const all = this.editor().now()?.choices?.[field] ?? [];
    const has = this.text(field);
    return has && !all.includes(has) ? [...all, has] : all;
  }

  protected bad(wrong: Problem[]): 'true' | null {
    return wrong.some((p) => p.level === 'error') ? 'true' : null;
  }

  protected set(field: string, value: string): void {
    const i = this.index();
    this.editor().edit((d) => setProject(d, i, field, value), `projects/${i}/${field}`);
  }
}

let forms = 0;
