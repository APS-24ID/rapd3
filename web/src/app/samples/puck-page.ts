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
import { Router, RouterLink } from '@angular/router';

import type { BeamSession, Problem } from '../api/client';
import { fullDate } from '../format';
import { HUB } from '../hub';
import {
  EMPTY,
  addProject,
  blankPuck,
  copied,
  dropProject,
  named,
  remaining,
  said,
  setPuck,
} from './draft';
import { Editor, message } from './editor';
import type { Unsaved } from './leave';
import { ProjectForm } from './project-form';
import { PuckGrid } from './puck-grid';
import { Review } from './review';

/** The puck name that stands for one still to be made; names of pucks are upper case. */
const NEW = 'new';

/** A puck's samples, to look at and change; or a new puck (sample sheet note, 7.1). */
@Component({
  selector: 'r-puck-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, PuckGrid, ProjectForm, Review],
  template: `
    <main>
      <div class="crumb">
        <a routerLink="/samples">Samples</a> › <a [routerLink]="['/groups', id(), 'samples']">{{ group() }}</a>
      </div>
      @let puck = editor.draft().pucks[0];
      <div class="hd">
        <h1>{{ name() === 'new' ? 'New puck' : 'Puck ' + name() }}</h1>
        @if (puck && name() !== 'new') {
          <span class="links">
            <a [routerLink]="['/groups', id(), 'pucks', 'new']" [queryParams]="{ name: name() }">Fill it again</a>
            <a [routerLink]="['/groups', id(), 'pucks', 'new']" [queryParams]="{ from: name() }">Copy to a new puck</a>
          </span>
        }
      </div>
      @if (error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }
      @if (saved(); as s) { <p class="note" role="status">{{ s }}</p> }
      @if (puck) {
        <div [attr.inert]="editor.saving() ? '' : null">
          <section class="card" aria-label="The puck">
            <div class="top">
              <label>Puck name
                <input class="in" autocomplete="off" spellcheck="false" [value]="said(puck.name)" [attr.aria-invalid]="ofPuck().length ? 'true' : null" (focus)="editor.settle()" (input)="rename($any($event.target).value)" />
              </label>
              <label>For session
                <select class="in" (change)="forSession($any($event.target).value)">
                  <option value="" [selected]="!editor.draft().session_id">as they are</option>
                  @for (s of sessions(); track s.session_id) {
                    <option [value]="s.session_id" [selected]="s.session_id === editor.draft().session_id">{{ s.session_number ?? 'no number' }} · {{ s.beamline }} · {{ when(s.start_time) }}</option>
                  }
                </select>
              </label>
              <span class="sub">{{ filled() }} of {{ puck.samples.length }} positions filled</span>
            </div>
            @for (p of ofPuck(); track $index) {
              <p [class]="p.level === 'error' ? 'bad' : 'warn'">{{ p.message }}</p>
            }
            <r-puck-grid [editor]="editor" />
          </section>
          @for (project of editor.draft().projects; track $index; let i = $index) {
            <section class="card" [attr.aria-label]="'New project ' + (i + 1)">
              <div class="hd">
                <h2>New project {{ said(project.values['project_name']) }}</h2>
                <button type="button" class="btn" (click)="drop(i)">Do not make it</button>
              </div>
              <p class="sub">Only its name is needed now. It is saved with the puck.</p>
              <r-project-form [editor]="editor" [index]="i" />
            </section>
          }
          <section class="card" aria-label="Saving">
            <r-review [editor]="editor" (go)="editor.target.set({ where: $event.where, field: $event.field ?? null })" (save)="save($event)">
              <button type="button" class="btn" (click)="add()">New project</button>
              @if (editor.changed()) { <button type="button" class="btn" (click)="discard()">Discard changes</button> }
            </r-review>
          </section>
        </div>
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    .links { display: flex; gap: 14px; }
    .top { display: flex; flex-wrap: wrap; gap: 10px 18px; align-items: end; margin-bottom: 14px; }
    .top label { font-size: 13px; } .top .in { display: block; margin-top: 3px; }
  `,
})
export class PuckPage implements Unsaved {
  /** The group's id. */
  readonly id = input.required<string>();
  /** The puck's name, or `new`. Set by the route. */
  readonly puck = input.required<string>();
  /** For a new puck: one whose samples it starts with. */
  readonly from = input<string | undefined>();
  /** For a new puck: its name, such as that of one being filled again. */
  readonly named = input<string | undefined>(undefined, { alias: 'name' });

  private readonly hub = inject(HUB);
  private readonly router = inject(Router);
  private readonly tasks = inject(PendingTasks);
  protected readonly editor = new Editor();
  protected readonly name = computed(() => this.puck());
  protected readonly group = signal('…');
  protected readonly sessions = signal<BeamSession[]>([]);
  protected readonly error = signal<string | null>(null);
  protected readonly saved = signal<string | null>(null);
  protected readonly said = said;
  protected readonly when = fullDate;
  protected readonly filled = computed(
    () => this.editor.draft().pucks[0]?.samples.filter(named).length ?? 0,
  );
  protected readonly ofPuck = computed<Problem[]>(() =>
    (this.editor.plan()?.problems ?? []).filter((p) => p.where === 'pucks/0' && p.level !== 'note'),
  );
  /** The address just saved to: it has what is on the page already. */
  private here = '';
  private asked = 0;
  /** While the address follows a save, nothing is lost by it. */
  private leavingSaved = false;

  constructor() {
    effect(() => {
      const address = [this.id(), this.puck(), this.from(), this.named()].join('/');
      untracked(() => {
        if (address !== this.here) void this.tasks.run(() => this.read());
        this.here = address;
      });
    });
  }

  unsaved(): boolean {
    return !this.leavingSaved && this.editor.changed();
  }

  private async read(): Promise<void> {
    const mine = ++this.asked;
    const [id, name, from] = [this.id(), this.puck(), this.from()];
    this.error.set(null);
    this.saved.set(null);
    try {
      const [group, now, sessions] = await Promise.all([
        this.hub.group(id),
        this.hub.sheetNow(id, name === NEW ? undefined : [name]),
        this.hub.sessions({ group_id: id, limit: 50 }),
      ]);
      if (mine !== this.asked) return;
      this.group.set(group.data.group_name);
      this.sessions.set(sessions.data.sessions);
      const { draft, positions } = now.data;
      const like = draft.pucks.find((p) => p.name === (name === NEW ? from : name));
      if (name !== NEW && !like) {
        this.error.set(`${group.data.group_name} has no puck ${name} now.`);
        return;
      }
      const puck =
        name === NEW
          ? blankPuck(positions, {
              name: this.named() ?? null,
              filling: NEW,
              samples: like ? copied(like) : [],
            })
          : like!;
      this.editor.load(id, now.data, { ...draft, projects: [], pucks: [puck] });
    } catch (e) {
      if (mine === this.asked) this.error.set(`Could not read the puck: ${message(e)}`);
    }
  }

  protected rename(name: string): void {
    this.editor.edit((d) => setPuck(d, 0, { name: name || null }), 'puck name');
  }

  protected forSession(session: string): void {
    this.editor.edit((d) => ({ ...d, session_id: session || null }));
  }

  protected add(): void {
    this.editor.edit((d) => addProject(d, ''));
    const where = `projects/${this.editor.draft().projects.length - 1}`;
    this.editor.target.set({ where, field: 'project_name' });
  }

  protected drop(i: number): void {
    this.editor.edit((d) => dropProject(d, i));
  }

  protected discard(): void {
    void this.tasks.run(() => this.read());
  }

  protected async save(leaveOut: boolean): Promise<void> {
    const draft = this.editor.draft();
    const done = await this.editor.save(leaveOut);
    if (!done) return;
    const { plan, waits, refused } = done;
    if (waits && !leaveOut) return this.toGroup();
    const name = plan.pucks[0]?.name ?? this.puck();
    const left = [
      leaveOut ? ` ${plan.left_out} left out, still here to correct.` : '',
      waits ? ` ${waits} still wait for ${plan.system}.` : '',
    ].join('');
    try {
      const { data: now } = await this.hub.sheetNow(this.id(), [name]);
      if (refused && !now.draft.pucks.length) return this.toGroup();
      const fresh = now.draft.pucks[0] ?? blankPuck(now.positions, { name });
      const base = { ...now.draft, projects: [], pucks: [fresh], session_id: draft.session_id };
      this.editor.load(this.id(), now, base);
      const rest = leaveOut ? remaining(draft, plan, now) : EMPTY;
      if (rest.pucks.length || rest.projects.length) {
        this.editor.edit(() => ({ ...rest, pucks: rest.pucks.length ? rest.pucks : base.pucks }));
      }
      this.saved.set(refused ? `Saved ${name}, but ${refused}${left}` : `Saved ${name}.${left}`);
    } catch (e) {
      this.error.set(`It was saved, but could not be read again: ${message(e)}`);
      return;
    }
    if (name !== this.puck()) {
      this.here = [this.id(), name, undefined, undefined].join('/');
      this.leavingSaved = true;
      await this.router.navigate(['/groups', this.id(), 'pucks', name], { replaceUrl: true });
      this.leavingSaved = false;
    }
  }

  /** The group's page shows what waits, and what was refused. */
  private async toGroup(): Promise<void> {
    this.leavingSaved = true;
    await this.router.navigate(['/groups', this.id(), 'samples']);
  }
}
