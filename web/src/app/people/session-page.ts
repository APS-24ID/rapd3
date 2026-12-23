import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { fullDate } from '../format';
import { HUB } from '../hub';
import { EVERYTHING, RECORDS, follow } from '../live/follow';
import { DATASETS_PAGE, SAMPLES_MOST, groupNames, projectNames, together } from './read';
import { WorkView } from './work';

/** A session: its datasets as they come, and its samples (web design, 5.3). */
@Component({
  selector: 'r-session-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, WorkView],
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
        <r-work [work]="p" [address]="['/sessions', id()]" [before]="before()" [projects]="p.projects" />
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    .path { overflow-wrap: anywhere; }
  `,
})
export class SessionPage {
  readonly id = input.required<string>();
  /** Datasets after this one, newest first. */
  readonly before = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly followed = follow(async () => {
    const id = this.id();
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
    return {
      data: {
        session,
        groups,
        projects,
        samples: samples.samples,
        moreSamples: samples.next !== null,
        ...processing,
      },
      seq,
    };
  }, [...EVERYTHING, ...RECORDS]);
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
      this.before();
      untracked(() => this.followed.restart());
    });
  }
}
