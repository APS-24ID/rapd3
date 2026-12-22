import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import type { JobPlace, Queue } from '../api/client';
import { between, dateTime, seconds } from '../format';
import { HUB } from '../hub';
import { follow } from '../live/follow';
import { nameOf, waitingFor } from '../ui/rows';
import { StateChip } from '../ui/state-chip';

/**
 * The queue in the order jobs are given out, what runs, and the last day's jobs that
 * gave no result (web design, 5.9). It only shows: cancelling from here waits for
 * sign-in, since the record says who cancelled.
 */
@Component({
  selector: 'r-jobs-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateChip],
  template: `
    <main>
      <h1>Jobs</h1>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the jobs: {{ e }}</p>
      }
      @if (now(); as q) {
        <section class="card" aria-label="Running">
          <h2>Running ({{ q.running.length }})</h2>
          @if (q.running.length) {
            <div class="tb">
              <table class="t">
                <thead>
                  <tr>
                    <th scope="col">Dataset</th>
                    <th scope="col">Pipeline</th>
                    <th scope="col">Worker</th>
                    <th scope="col">Last step done</th>
                    <th scope="col" class="n">Running for</th>
                  </tr>
                </thead>
                <tbody>
                  @for (p of q.running; track p.job.job_id) {
                    <tr>
                      <td class="name">@if (p.dataset; as d) { <a [routerLink]="['/datasets', d.dataset_id]">{{ name(d) }}</a> }</td>
                      <td>{{ p.job.pipeline }}</td>
                      <td>{{ p.job.worker }}{{ p.job.attempt > 1 ? ', attempt ' + p.job.attempt : '' }}</td>
                      <td>{{ p.job.step }}</td>
                      <td class="n">{{ age(p.job.started_at, q.at) }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          } @else {
            <p class="sub">Nothing is running.</p>
          }
        </section>

        <section class="card" aria-label="Waiting">
          <div class="hd">
            <h2>Waiting ({{ q.n_waiting }})</h2>
            <span class="sub">in the order they will be given out</span>
          </div>
          @if (q.waiting.length) {
            <div class="tb">
              <table class="t">
                <thead>
                  <tr>
                    <th scope="col">Dataset</th>
                    <th scope="col">Pipeline</th>
                    <th scope="col" class="n">Priority</th>
                    <th scope="col">Why it waits</th>
                    <th scope="col" class="n">Queued for</th>
                  </tr>
                </thead>
                <tbody>
                  @for (p of q.waiting; track p.job.job_id) {
                    <tr>
                      <td class="name">@if (p.dataset; as d) { <a [routerLink]="['/datasets', d.dataset_id]">{{ name(d) }}</a> }</td>
                      <td>{{ p.job.pipeline }}@if (p.job.standard) { <span class="sub"> standard</span> }</td>
                      <td class="n">{{ p.job.priority }}</td>
                      <td>{{ why(p, q) }}</td>
                      <td class="n">{{ age(p.job.queued_at, q.at) }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
            @if (q.n_waiting > q.waiting.length) {
              <p class="sub">The first {{ q.waiting.length }} are shown.</p>
            }
          } @else {
            <p class="sub">Nothing is waiting.</p>
          }
        </section>

        <section class="card" aria-label="Ended without a result">
          <div class="hd">
            <h2>Ended without a result</h2>
            <span class="sub">in the last 24 hours, newest first</span>
          </div>
          @if (q.ended.length) {
            <div class="tb">
              <table class="t">
                <thead>
                  <tr>
                    <th scope="col">Ended</th>
                    <th scope="col">State</th>
                    <th scope="col">Dataset</th>
                    <th scope="col">Pipeline</th>
                    <th scope="col">Why</th>
                    <th scope="col" class="hs">Worker</th>
                  </tr>
                </thead>
                <tbody>
                  @for (p of q.ended; track p.job.job_id) {
                    <tr>
                      <td class="mono">{{ when(p.job.ended_at) }}</td>
                      <td><r-state [state]="p.job.state" /></td>
                      <td class="name">@if (p.dataset; as d) { <a [routerLink]="['/datasets', d.dataset_id]">{{ name(d) }}</a> }</td>
                      <td>{{ p.job.pipeline }}</td>
                      <td class="why">{{ p.job.reason }}</td>
                      <td class="hs">{{ p.job.worker }}{{ p.job.attempt > 1 ? ', attempt ' + p.job.attempt : '' }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          } @else {
            <p class="sub">None.</p>
          }
        </section>
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    .name, .why { overflow-wrap: anywhere; }
    .why { min-width: 160px; }
  `,
})
export class JobsPage {
  private readonly hub = inject(HUB);
  private readonly followed = follow(() => this.hub.queue());
  protected readonly now = this.followed.data;
  protected readonly error = this.followed.error;

  protected readonly when = dateTime;
  protected readonly name = nameOf;

  constructor() {
    this.followed.restart();
  }

  protected why(p: JobPlace, q: Queue): string {
    const said = waitingFor(p);
    if (said) return said;
    const first = [...q.running, ...q.waiting].find((o) => o.job.job_id === p.job.waits_for);
    return first ? `${first.job.pipeline} goes first` : 'not offered yet';
  }

  protected age(from: string | null, at: string): string {
    return seconds(between(from, Date.parse(at)));
  }
}
