import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { Beamline, JobPlace } from '../api/client';
import { between, count, dateTime, fileName, seconds } from '../format';
import { HUB } from '../hub';
import { follow } from '../live/follow';
import { Rows, nameOf, waitingFor } from '../ui/rows';
import { StateChip } from '../ui/state-chip';

/** Beamline status, where staff start (web design, 5.1). */
@Component({
  selector: 'r-status-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Rows, StateChip],
  template: `
    <main>
      <div class="hd">
        <h1>Beamline status</h1>
        @if (now(); as s) {
          <span class="sub">
            <a routerLink="/infrastructure">Workers</a>: {{ s.workers.busy }} busy, {{ s.workers.idle }} idle{{ s.workers.offline ? ', ' + s.workers.offline + ' offline' : '' }}
            · <a routerLink="/jobs">Queue</a>: {{ s.waiting ? s.waiting + ' waiting, the oldest ' + age(s.oldest_waiting, s.at) : 'nothing waiting' }}
          </span>
        }
      </div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the status: {{ e }}</p>
      }
      @if (now(); as s) {
        @if (s.attention.jobs.length || s.attention.refused.length) {
          <section class="card" aria-label="Needs attention">
            <h2>Needs attention</h2>
            <ul class="plain">
              @for (p of s.attention.jobs; track p.job.job_id) {
                <li>
                  <r-state [state]="p.job.state" [label]="p.job.state === 'queued' ? 'waiting' : p.job.state" />
                  {{ p.job.pipeline }}
                  @if (p.dataset; as d) { on <a [routerLink]="['/datasets', d.dataset_id]">{{ name(d) }}</a> }
                  <span class="sub">{{ when(p.job.ended_at ?? p.job.queued_at) }}</span>
                  <div class="why">{{ why(p) }}</div>
                </li>
              }
              @for (r of s.attention.refused; track r.seq) {
                <li>
                  <r-state state="failed" label="signal refused" />
                  {{ r.sender }} <span class="sub">{{ when(r.at) }}</span>
                  <div class="why">{{ r.reason }}</div>
                </li>
              }
            </ul>
          </section>
        }
        <div class="g2">
          @for (b of s.beamlines; track b.beamline) {
            <section class="card" [attr.aria-label]="title(b)">
              <div class="hd">
                <h2>{{ title(b) }}</h2>
                @if (b.beamline) {
                  <a routerLink="/datasets" [queryParams]="{ beamline: b.beamline }">All its datasets</a>
                }
              </div>
              @for (c of b.coming; track c.received) {
                <p class="coming">
                  <r-state state="anticipated" label="about to collect" />
                  {{ file(c.key) || c.kind }}{{ c.images ? ', ' + number(c.images) + ' images' : '' }}
                </p>
              }
              @if (b.datasets.length) {
                <r-rows [datasets]="b.datasets" [narrow]="true" />
              } @else {
                <p class="sub">No datasets yet.</p>
              }
            </section>
          }
        </div>
        @if (!s.beamlines.length) {
          <section class="card"><p class="sub">No datasets yet.</p></section>
        }
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    ul.plain li { padding: 7px 0; border-bottom: 1px solid var(--soft); }
    ul.plain li:last-child { border-bottom: 0; }
    li .sub { margin-left: 6px; }
    .why { color: var(--mute); overflow-wrap: anywhere; margin-top: 2px; }
    .coming { margin: 0 0 8px; }
  `,
})
export class StatusPage {
  private readonly hub = inject(HUB);
  private readonly followed = follow(() => this.hub.status());
  protected readonly now = this.followed.data;
  protected readonly error = this.followed.error;
  /** The unnamed are only "other" where some are named. */
  private readonly named = computed(() => this.now()?.beamlines.some((b) => b.beamline) ?? false);

  protected readonly when = dateTime;
  protected readonly name = nameOf;
  protected readonly file = fileName;
  protected readonly number = count;

  constructor() {
    this.followed.restart();
  }

  protected title(b: Beamline): string {
    return b.beamline ? `Beamline ${b.beamline}` : this.named() ? 'From no beamline' : 'Datasets';
  }

  protected why(p: JobPlace): string {
    return p.job.reason ?? waitingFor(p) ?? '';
  }

  protected age(from: string | null, at: string): string {
    return seconds(between(from, Date.parse(at)));
  }
}
