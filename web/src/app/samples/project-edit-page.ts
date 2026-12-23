import {
  ChangeDetectionStrategy,
  Component,
  PendingTasks,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { HUB } from '../hub';
import { EMPTY, addProject, said } from './draft';
import { Editor, message } from './editor';
import type { Unsaved } from './leave';
import { ProjectForm } from './project-form';
import { Review } from './review';

/** A project's form: one that is there (`/projects/:id/edit`), or a group's new one. */
@Component({
  selector: 'r-project-edit-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, ProjectForm, Review],
  template: `
    <main>
      <div class="crumb">
        @if (project(); as p) {
          <a routerLink="/projects">Projects</a> › <a [routerLink]="['/projects', p]">{{ name() }}</a>
        } @else {
          <a routerLink="/samples">Samples</a> › <a [routerLink]="['/groups', group(), 'samples']">{{ name() }}</a>
        }
      </div>
      <h1>{{ project() ? 'Edit ' + name() : 'New project' }}</h1>
      @if (error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }
      @if (editor.draft().projects.length) {
        <section class="card" aria-label="Project" [attr.inert]="editor.saving() ? '' : null">
          <r-project-form [editor]="editor" />
        </section>
        <section class="card" aria-label="Saving">
          <r-review [editor]="editor" (go)="editor.target.set({ where: $event.where, field: $event.field ?? null })" (save)="save()">
            <button type="button" class="btn" [disabled]="!editor.canUndo()" (click)="editor.undo()">Undo</button>
          </r-review>
        </section>
        @if (!project()) { <p class="sub">Models and free sets can be added once it is saved.</p> }
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
})
export class ProjectEditPage implements Unsaved {
  /** The project's id. */
  readonly project = input<string | undefined>();
  /** Or the id of the group it is to be made for. */
  readonly group = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly router = inject(Router);
  private readonly tasks = inject(PendingTasks);
  protected readonly editor = new Editor();
  protected readonly name = signal('…');
  protected readonly error = signal<string | null>(null);
  private done = false;
  private asked = 0;

  constructor() {
    effect(() => {
      const [project, group] = [this.project(), this.group()];
      untracked(() => void this.tasks.run(() => this.read(project, group)));
    });
  }

  unsaved(): boolean {
    return !this.done && this.editor.changed();
  }

  private async read(project: string | undefined, group: string | undefined): Promise<void> {
    const mine = ++this.asked;
    try {
      const of = project ? (await this.hub.project(project)).data : null;
      const groupId = of?.group_id ?? group!;
      const [{ data: now }, about] = await Promise.all([
        this.hub.sheetNow(groupId),
        of ? null : this.hub.group(groupId),
      ]);
      if (mine !== this.asked) return;
      this.name.set(of?.project_name ?? about?.data.group_name ?? '');
      const row = now.draft.projects.find((r) => r.id === project);
      if (project && !row) {
        this.error.set('This project is retired, so it cannot be changed.');
        return;
      }
      const base = { ...now.draft, pucks: [], projects: row ? [row] : [] };
      this.editor.load(groupId, now, row ? base : addProject({ ...EMPTY, taken: base.taken }, ''));
    } catch (e) {
      if (mine === this.asked) this.error.set(`Could not read the project: ${message(e)}`);
    }
  }

  protected async save(): Promise<void> {
    const name = said(this.editor.draft().projects[0].values['project_name']).trim();
    const saved = await this.editor.save(false);
    if (!saved) return;
    if (saved.refused) {
      this.editor.error.set(saved.refused); // what was typed is still here
      return;
    }
    this.done = true;
    const project = this.project() ?? (await this.made(name));
    await this.router.navigate(project ? ['/projects', project] : ['/groups', this.group(), 'samples']);
  }

  private async made(name: string): Promise<string | null> {
    const now = await this.hub.sheetNow(this.group()!).catch(() => null);
    return now?.data.draft.projects.find((r) => said(r.values['project_name']) === name)?.id ?? null;
  }
}
