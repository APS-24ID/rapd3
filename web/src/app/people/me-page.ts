import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  untracked,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import type { BeamSession, Processing, Project } from '../api/client';
import { fullDate } from '../format';
import { OwnName } from '../groups/own-name';
import { HUB, Session } from '../hub';
import { EVERYTHING, RECORDS, follow } from '../live/follow';
import { Rows } from '../ui/rows';
import { type Names, together } from './read';

/** How many of each the page shows of a group's. */
const SHOWN = 5;

interface GroupWork {
  id: string;
  name: string;
  sessions: BeamSession[];
  projects: Project[];
  datasets: Processing[];
  samples: Names;
}

/** Whether a session has beamtime at `now`. */
export function isRunning(s: BeamSession, now: number): boolean {
  if (!s.start_time || !s.end_time || s.retired) return false;
  return Date.parse(s.start_time) <= now && now < Date.parse(s.end_time);
}

/**
 * A person's own groups: their sessions, projects and newest datasets (web design,
 * 5.2). As the start page, it opens the session that is running, if one is.
 */
@Component({
  selector: 'r-me-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Rows, OwnName],
  template: `
    <main>
      <h1>My work</h1>
      <r-own-name />
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read your groups’ work: {{ e }}</p>
      }
      @if (!mine().length) {
        <p class="sub">You are in no group yet. Beamline staff can add you to one.</p>
      }
      @for (g of groups(); track g.id) {
        <div class="hd"><h2><a [routerLink]="['/groups', g.id]">{{ g.name }}</a></h2><a [routerLink]="['/groups', g.id, 'samples']">Pucks and samples</a></div>
        <div class="g2">
          <section class="card" [attr.aria-label]="'Sessions of ' + g.name">
            <div class="hd"><h3>Sessions</h3><a routerLink="/sessions" [queryParams]="{ group_id: g.id }">All</a></div>
            <table class="t">
              <tbody>
                @for (s of g.sessions; track s.session_id) {
                  <tr>
                    <td><a [routerLink]="['/sessions', s.session_id]">{{ s.session_number ?? 'no number' }}</a></td>
                    <td>{{ s.beamline }}</td>
                    <td>{{ when(s.start_time) }}</td>
                    <td>@if (running(s)) { <span class="chip run">now</span> }</td>
                  </tr>
                } @empty { <tr><td class="sub">No sessions yet.</td></tr> }
              </tbody>
            </table>
          </section>
          <section class="card" [attr.aria-label]="'Projects of ' + g.name">
            <div class="hd"><h3>Projects</h3><a routerLink="/projects" [queryParams]="{ group_id: g.id }">All</a></div>
            <table class="t">
              <tbody>
                @for (p of g.projects; track p.project_id) {
                  <tr>
                    <td class="name"><a [routerLink]="['/projects', p.project_id]">{{ p.project_name }}</a></td>
                    <td>{{ p.ligand }}</td>
                    <td>{{ p.spacegroup }}</td>
                  </tr>
                } @empty { <tr><td class="sub">No projects yet.</td></tr> }
              </tbody>
            </table>
          </section>
        </div>
        <section class="card" [attr.aria-label]="'Newest datasets of ' + g.name">
          <h3>Newest datasets</h3>
          @if (g.datasets.length) {
            <r-rows [datasets]="g.datasets" [beamlines]="true" [samples]="g.samples" />
          } @else {
            <p class="sub">None in these sessions yet.</p>
          }
        </section>
      }
      @if (!groups() && mine().length && !error()) { <p class="sub">Reading…</p> }
    </main>
  `,
  styles: `
    h2 { margin: 22px 0 0; }
    .hd h3 { margin: 0 0 6px; }
    .name { overflow-wrap: anywhere; }
  `,
})
export class MePage {
  /** Whether this is the site's start page, given by its route. */
  readonly start = input(false);

  private readonly hub = inject(HUB);
  private readonly router = inject(Router);
  private readonly person = inject(Session).person;
  protected readonly mine = computed(() => this.person()?.groups ?? []);
  private readonly followed = follow(async () => {
    const each = await together(...this.mine().map((g) => this.work(g.group_id, g.group_name)));
    // With no group there is nothing to follow, nor a read to follow it from
    return { data: each.data, seq: Number.isFinite(each.seq) ? each.seq : 0 };
  }, [...EVERYTHING, ...RECORDS]);
  protected readonly groups = this.followed.data;
  protected readonly error = this.followed.error;
  protected readonly when = fullDate;
  private opened = false;

  constructor() {
    effect(() => {
      this.mine();
      untracked(() => {
        if (this.mine().length) this.followed.restart();
      });
    });
    effect(() => {
      const groups = this.groups();
      if (!groups || !this.start() || this.opened) return;
      this.opened = true;
      const now = groups.flatMap((g) => g.sessions).filter((s) => this.running(s));
      if (now.length === 1) {
        void this.router.navigate(['/sessions', now[0].session_id], { replaceUrl: true });
      }
    });
  }

  protected running(s: BeamSession): boolean {
    return isRunning(s, Date.now());
  }

  private async work(id: string, name: string) {
    const { data, seq } = await together(
      this.hub.sessions({ group_id: id, limit: SHOWN }),
      this.hub.projects({ group_id: id, limit: SHOWN }),
      this.hub.samples({ group_id: id, limit: 500 }),
    );
    const [sessions, projects, samples] = data;
    const pages = await together(
      ...sessions.sessions.map((s) => this.hub.processingPage({ session_id: s.session_id, limit: SHOWN })),
    );
    const datasets = pages.data
      .flatMap((p) => p.datasets)
      .sort((a, b) => b.dataset.created.localeCompare(a.dataset.created))
      .slice(0, SHOWN);
    const work: GroupWork = {
      id,
      name,
      sessions: sessions.sessions,
      projects: projects.projects,
      datasets,
      samples: new Map(samples.samples.map((s) => [s.sample_id, s.sample_name])),
    };
    return { data: work, seq: Math.min(seq, pages.seq) };
  }
}
