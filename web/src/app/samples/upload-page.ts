import {
  ChangeDetectionStrategy,
  Component,
  PendingTasks,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { type Problem, sheetDownload } from '../api/client';
import { HUB } from '../hub';
import { EMPTY, named, remaining, said, setPuck } from './draft';
import { Editor, message } from './editor';
import type { Unsaved } from './leave';
import { ProjectForm } from './project-form';
import { PuckGrid } from './puck-grid';
import { Review } from './review';

const LARGEST = 5_000_000;

/** A sheet uploaded: what it would do, corrected here if need be, and saved (note, 7.2). */
@Component({
  selector: 'r-upload-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, PuckGrid, ProjectForm, Review],
  template: `
    <main>
      <div class="crumb">
        <a routerLink="/samples">Samples</a> › <a [routerLink]="['/groups', id(), 'samples']">{{ group() }}</a>
      </div>
      <h1>Upload a sample sheet{{ group() === '…' ? '' : ' to ' + group() }}</h1>
      @if (error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }
      @if (saved(); as s) {
        <p class="note" role="status">
          {{ s }} <a [routerLink]="['/groups', id(), 'samples']">See the group’s samples</a>
        </p>
      }
      @if (!open()) {
        <section class="card drop" aria-label="Choose a sheet" [class.over]="over()" (dragover)="drag($event, true)" (dragleave)="drag($event, false)" (drop)="dropped($event)">
          <p>Choose a filled sample sheet, or drop it here. Nothing is saved until you have seen what it would change.</p>
          <label class="btn main">{{ reading() ? 'Reading…' : 'Choose a sheet' }}
            <input type="file" accept=".xlsx" class="hide" [disabled]="reading()" (change)="chosen($event)" />
          </label>
          <p class="sub">
            Excel files (.xlsx). <a [href]="blank()" download>Download a blank sheet</a>, or <a [href]="filled()" download>one with what the group has now</a>.
          </p>
        </section>
      } @else {
        <div [attr.inert]="editor.saving() ? '' : null">
          <section class="card" aria-label="What the sheet would do">
            <div class="hd"><h2>{{ file()?.name ?? 'Still to correct' }}</h2></div>
            <r-review [editor]="editor" [full]="true" (go)="goTo($event)" (save)="save($event)">
              <button type="button" class="btn" [disabled]="!editor.canUndo()" (click)="editor.undo()">Undo</button>
              <button type="button" class="btn" (click)="another()">Choose another sheet</button>
            </r-review>
          </section>
          <section class="card" aria-label="Its contents">
            <h2>Correct it here</h2>
            <div class="tabs" role="tablist" aria-label="Parts of the sheet">
              <button type="button" role="tab" class="btn" [attr.aria-selected]="tab() === -1" (click)="tab.set(-1)">Projects ({{ editor.draft().projects.length }})</button>
              @for (p of editor.draft().pucks; track $index) {
                @if (shown($index)) {
                  <button type="button" role="tab" class="btn" [attr.aria-selected]="tab() === $index" (click)="tab.set($index)">{{ said(p.name) || p.tab || 'Puck' }}@if (wrong($index); as n) { <span class="bad"> · {{ n }}</span> }</button>
                }
              }
            </div>
            @if (tab() === -1) {
              @for (p of editor.draft().projects; track $index) {
                <details [open]="at() === $index || editor.draft().projects.length === 1">
                  <summary>{{ said(p.values['project_name']) || 'No name' }}@if (wrongProject($index); as n) { <span class="bad"> · {{ n }}</span> }</summary>
                  <r-project-form [editor]="editor" [index]="$index" />
                </details>
              } @empty { <p class="sub">No projects.</p> }
            } @else if (editor.draft().pucks[tab()]; as puck) {
              <label class="name">Puck name
                <input class="in" autocomplete="off" [value]="said(puck.name)" (focus)="editor.settle()" (input)="rename($any($event.target).value)" />
              </label>
              @for (i of [tab()]; track i) { <r-puck-grid [editor]="editor" [index]="i" /> }
            }
          </section>
        </div>
      }
    </main>
  `,
  styles: `
    .drop { border-style: dashed; text-align: center; padding: 34px 16px; }
    .drop.over { background: var(--part); border-color: var(--link); }
    .hide { position: absolute; opacity: 0; width: 1px; height: 1px; }
    label.btn { position: relative; cursor: pointer; } label.btn:focus-within { outline: 2px solid var(--link); outline-offset: 2px; }
    .tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
    .tabs [aria-selected='true'] { border-color: var(--link); color: var(--link); font-weight: 600; }
    details { border-top: 1px solid var(--line); padding: 8px 0; } summary { cursor: pointer; font-weight: 600; }
    .name { display: block; font-size: 13px; margin-bottom: 12px; } .name .in { display: block; margin-top: 3px; }
  `,
})
export class UploadPage implements Unsaved {
  /** The group's id. */
  readonly id = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly tasks = inject(PendingTasks);
  protected readonly editor = new Editor();
  protected readonly group = signal('…');
  protected readonly error = signal<string | null>(null);
  protected readonly saved = signal<string | null>(null);
  protected readonly open = signal(false);
  protected readonly reading = signal(false);
  protected readonly over = signal(false);
  /** The sheet, to be kept with what it did. */
  protected readonly file = signal<{ name: string; content: string } | null>(null);
  /** Which part is shown: a puck, or -1 for the projects. */
  protected readonly tab = signal(-1);
  /** The project whose form is open. */
  protected readonly at = signal<number | null>(null);
  protected readonly said = said;
  protected readonly blank = computed(() => sheetDownload(this.id(), true));
  protected readonly filled = computed(() => sheetDownload(this.id()));

  constructor() {
    effect(() => {
      const id = this.id();
      untracked(
        () =>
          void this.tasks.run(async () => {
            try {
              this.group.set((await this.hub.group(id)).data.group_name);
            } catch (e) {
              this.error.set(message(e));
            }
          }),
      );
    });
  }

  unsaved(): boolean {
    return this.open() && this.editor.changed();
  }

  protected drag(e: DragEvent, over: boolean): void {
    e.preventDefault();
    this.over.set(over);
  }

  protected dropped(e: DragEvent): void {
    this.drag(e, false);
    const file = e.dataTransfer?.files[0];
    if (file) void this.take(file);
  }

  protected chosen(e: Event): void {
    const chooser = e.target as HTMLInputElement;
    const file = chooser.files?.[0];
    chooser.value = ''; // so that the same file, corrected in Excel, can be chosen again
    if (file) void this.take(file);
  }

  protected async take(file: File): Promise<void> {
    if (this.reading()) return;
    this.error.set(null);
    this.saved.set(null);
    if (file.size > LARGEST) {
      this.error.set(`${file.name} is larger than ${LARGEST / 1_000_000} MB, so it is not a sample sheet.`);
      return;
    }
    this.reading.set(true);
    try {
      const [draft, now, content] = await Promise.all([
        this.hub.readSheet(this.id(), file),
        this.hub.sheetNow(this.id()),
        base64(file),
      ]);
      this.file.set({ name: file.name, content });
      this.editor.load(this.id(), now.data, draft, true);
      this.tab.set(draft.projects.length ? -1 : Math.max(0, draft.pucks.findIndex((p) => p.samples.some(named))));
      this.at.set(null);
      this.open.set(true);
    } catch (e) {
      this.error.set(`Could not read ${file.name}: ${message(e)}`);
    } finally {
      this.reading.set(false);
    }
  }

  protected another(): void {
    if (this.unsaved() && !globalThis.confirm('Leave this sheet without saving it?')) return;
    this.open.set(false);
    this.file.set(null);
  }

  /** Whether a puck has anything in it: a sheet has tabs for pucks that were not used. */
  protected shown(i: number): boolean {
    const p = this.editor.draft().pucks[i];
    return !!said(p.name) || p.samples.some(named) || this.wrong(i) > 0;
  }

  private errorsAt(match: (where: string) => boolean): number {
    const all = this.editor.plan()?.problems ?? [];
    return all.filter((p) => p.level === 'error' && match(p.where)).length;
  }

  protected wrong(i: number): number {
    return this.errorsAt((w) => w === `pucks/${i}` || w.startsWith(`pucks/${i}/`));
  }

  protected wrongProject(i: number): number {
    return this.errorsAt((w) => w === `projects/${i}`);
  }

  protected goTo(p: Problem): void {
    const [kind, i] = p.where.split('/');
    this.tab.set(kind === 'pucks' ? +i : -1);
    if (kind === 'projects') this.at.set(+i);
    this.editor.target.set({ where: p.where, field: p.field ?? null });
  }

  protected rename(name: string): void {
    const i = this.tab();
    this.editor.edit((d) => setPuck(d, i, { name: name || null }), `puck ${i}`);
  }

  protected async save(leaveOut: boolean): Promise<void> {
    const draft = this.editor.draft();
    const done = await this.editor.save(leaveOut, this.file() ?? undefined);
    if (!done) return;
    const { plan, waits, refused } = done;
    const more = [
      refused ? ` But ${refused}` : '',
      waits ? ` ${waits} changes still wait for ${plan.system}: the group’s samples page shows them.` : '',
    ].join('');
    this.file.set(null);
    this.open.set(false);
    this.saved.set(`Saved.${more}`);
    if (!leaveOut) {
      this.editor.load(this.id(), this.editor.now()!, EMPTY);
      return;
    }
    try {
      const { data: now } = await this.hub.sheetNow(this.id());
      const rest = remaining(draft, plan, now);
      this.saved.set(`Saved, leaving out ${plan.left_out}, still here to correct.${more}`);
      if (!rest.projects.length && !rest.pucks.length) return;
      this.editor.load(this.id(), now, rest, true);
      this.tab.set(rest.projects.length ? -1 : 0);
      this.open.set(true);
    } catch (e) {
      this.error.set(`It was saved, but what is left could not be shown: ${message(e)}`);
    }
  }
}

async function base64(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(text);
}
