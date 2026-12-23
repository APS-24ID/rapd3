import { ChangeDetectionStrategy, Component, effect, inject, input, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';

import { HUB } from '../hub';
import { RECORDS, follow } from '../live/follow';
import { RECORDS_PAGE, groupNames } from './read';

/** Every group's projects, those made last first, a page at a time. */
@Component({
  selector: 'r-projects-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    <main>
      <div class="hd">
        <h1>Projects{{ groupName() }}</h1>
        <span class="sub">
          newest first
          @if (group_id()) { · <a routerLink="/projects">every group’s</a> }
        </span>
      </div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the projects: {{ e }}</p>
      }
      <section class="card" aria-label="Projects">
        @if (page(); as p) {
          @if (p.projects.length) {
            <div class="tb">
              <table class="t">
                <thead>
                  <tr>
                    <th scope="col">Project</th>
                    <th scope="col">Group</th>
                    <th scope="col" class="hs">Ligand</th>
                    <th scope="col" class="hs">PDB codes</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  @for (r of p.projects; track r.project_id) {
                    <tr>
                      <td class="name"><a [routerLink]="['/projects', r.project_id]">{{ r.project_name }}</a></td>
                      <td class="name">
                        <a routerLink="/projects" [queryParams]="{ group_id: r.group_id }">{{ p.groups.get(r.group_id) ?? r.group_id }}</a>
                      </td>
                      <td class="hs name">{{ r.ligand }}</td>
                      <td class="hs name">{{ r.pdbs.join(', ') }}</td>
                      <td>{{ r.status.toLowerCase() }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          } @else {
            <p class="sub">No projects{{ before() ? ' before this one' : ' yet' }}.</p>
          }
          <nav class="pager" aria-label="pages">
            @if (before()) {
              <a routerLink="/projects" [queryParams]="{ group_id: group_id() }">Newest</a>
            }
            @if (p.next; as n) {
              <a routerLink="/projects" [queryParams]="{ group_id: group_id(), before: n }">Older</a>
            }
          </nav>
        } @else if (!error()) {
          <p class="sub">Reading…</p>
        }
      </section>
    </main>
  `,
  styles: `
    .name { overflow-wrap: anywhere; }
  `,
})
export class ProjectsPage {
  readonly before = input<string | undefined>();
  /** Only this group's. */
  readonly group_id = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly followed = follow(async () => {
    const group = this.group_id();
    const got = await this.hub.projects({ group_id: group, before: this.before(), limit: RECORDS_PAGE });
    const groups = await groupNames(this.hub, group ? [{ group_id: group }] : got.data.projects);
    return { data: { ...got.data, groups }, seq: got.seq };
  }, RECORDS);
  protected readonly page = this.followed.data;
  protected readonly error = this.followed.error;

  constructor() {
    effect(() => {
      this.before();
      this.group_id();
      untracked(() => this.followed.restart());
    });
  }

  protected groupName(): string {
    const id = this.group_id();
    return id ? ` of ${this.page()?.groups.get(id) ?? id}` : '';
  }
}
