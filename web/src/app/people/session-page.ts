import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { BeamSession, Read, Timeline } from '../api/client';
import { fullDate } from '../format';
import { HUB } from '../hub';
import { EVERYTHING, RECORDS, follow } from '../live/follow';
import { MORE, TimelineView } from '../timeline/timeline-view';
import { DATASETS_PAGE, type Names, SAMPLES_MOST, type Work, groupNames, projectNames, together } from './read';
import { WorkView } from './work';

/** What the page shows: the session, and one of its two views. */
interface Shown {
  session: BeamSession;
  groups: Names;
  timeline: Timeline | null;
  work: (Work & { projects: Names }) | null;
}

/**
 * A session (web design, 5.3): its timeline, the crystals and what was collected from
 * each, as it opens; or its datasets as a list, with its samples.
 */
@Component({
  selector: 'r-session-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, TimelineView, WorkView],
  template: `
    <main>
      <div class="crumb"><a routerLink="/sessions">Sessions</a></div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the session: {{ e }}</p>
      }
      @if (page(); as p) {
        <h1>
          Session {{ p.session.session_number ?? '' }}
          @if (p.session.retired) { <span class="chip tag">retired</span> }
        </h1>
        <section class="card" aria-label="About">
          <dl class="kv">
            <dt>Group</dt>
            <dd>
              <a routerLink="/sessions" [queryParams]="{ group_id: p.session.group_id }">{{ p.groups.get(p.session.group_id) ?? p.session.group_id }}</a>
              · <a [routerLink]="['/groups', p.session.group_id, 'samples']">its pucks and samples</a>
            </dd>
            @if (p.session.beamline; as b) { <dt>Beamline</dt><dd>{{ b }}</dd> }
            @if (p.session.start_time; as t) { <dt>Starts</dt><dd>{{ when(t) }}</dd> }
            @if (p.session.end_time; as t) { <dt>Ends</dt><dd>{{ when(t) }}</dd> }
            <dt>Status</dt><dd>{{ p.session.status.toLowerCase() }}</dd>
            @if (p.session.proprietary) { <dt>Access</dt><dd>proprietary</dd> }
            @if (p.session.filespace; as f) { <dt>Data in</dt><dd class="mono path">{{ f }}</dd> }
          </dl>
        </section>
        <nav class="views" aria-label="Views of the session">
          <a [routerLink]="['/sessions', id()]" [attr.aria-current]="listed() ? null : 'page'">Timeline</a>
          <a [routerLink]="['/sessions', id()]" [queryParams]="{ view: 'list' }" [attr.aria-current]="listed() ? 'page' : null">List</a>
        </nav>
        @if (p.timeline; as t) {
          <r-timeline [timeline]="t" (more)="show($event)" />
        }
        @if (p.work; as w) {
          <r-work [work]="w" [address]="['/sessions', id()]" [query]="{ view: 'list' }" [before]="before()" [projects]="w.projects" />
        }
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    .path { overflow-wrap: anywhere; }
    .views { display: flex; gap: 4px; margin-top: 16px; border-bottom: 1px solid var(--line); }
    .views a { padding: 8px 14px; border-bottom: 2px solid transparent; margin-bottom: -1px; color: var(--mute); font-weight: 600; }
    .views a[aria-current] { color: var(--ink); border-color: var(--link); }
  `,
})
export class SessionPage {
  readonly id = input.required<string>();
  /** Datasets after this one, newest first. */
  readonly before = input<string | undefined>();
  /** `list` for the datasets as a list; else the timeline. */
  readonly view = input<string | undefined>();
  protected readonly listed = computed(() => this.view() === 'list' || !!this.before());
  /** How many crystals the timeline shows with their collections. */
  private readonly most = signal(MORE);

  private readonly hub = inject(HUB);
  private readonly followed = follow(async (): Promise<Read<Shown>> => {
    const id = this.id();
    if (!this.listed()) {
      const { data, seq } = await together(this.hub.session(id), this.hub.timeline(id, this.most()));
      const [session, timeline] = data;
      return { data: { session, groups: await groupNames(this.hub, [session]), timeline, work: null }, seq };
    }
    const { data, seq } = await together(
      this.hub.session(id),
      this.hub.samples({ session_id: id, limit: SAMPLES_MOST }),
      this.hub.processingPage({ session_id: id, before: this.before(), limit: DATASETS_PAGE }),
    );
    const [session, samples, processing] = data;
    const [groups, projects] = await Promise.all([
      groupNames(this.hub, [session]),
      projectNames(this.hub, samples.samples),
    ]);
    const work = {
      projects,
      samples: samples.samples,
      moreSamples: samples.next !== null,
      ...processing,
    };
    return { data: { session, groups, timeline: null, work }, seq };
  }, [...EVERYTHING, ...RECORDS, 'picture.added']);
  /** Only the session asked for: never the one before it, while that one is read. */
  protected readonly page = computed(() => {
    const got = this.followed.data();
    return got?.session.session_id === this.id() ? got : null;
  });
  protected readonly error = this.followed.error;
  protected readonly when = fullDate;

  constructor() {
    effect(() => {
      this.id();
      untracked(() => this.most.set(MORE));
    });
    effect(() => {
      this.id();
      this.before();
      this.listed();
      untracked(() => this.followed.restart());
    });
  }

  protected show(most: number): void {
    this.most.set(most);
    this.followed.restart();
  }
}
