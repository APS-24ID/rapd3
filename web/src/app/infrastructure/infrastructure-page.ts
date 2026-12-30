import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  PendingTasks,
  computed,
  inject,
  signal,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { Infrastructure } from '../api/client';
import { between, bytes, clock, dateTime } from '../format';
import { HUB } from '../hub';
import { Icon } from '../ui/icon';
import { StateChip } from '../ui/state-chip';
import { parts, problems, serviceIcon } from './infrastructure-state';

/** How often the page asks again: heartbeats come every 10 s. */
const AGAIN_MS = 10_000;

@Component({
  selector: 'r-infrastructure-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [Icon, RouterLink, StateChip],
  template: `
    <main>
      <div class="hd">
        <h1>Infrastructure</h1>
        @if (now(); as i) {
          <span class="sub">as of {{ clock(i.at) }}, asked again every 10 s</span>
        }
      </div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not ask the hub: {{ e }}</p>
      }
      @if (now(); as i) {
        @if (problems().length) {
          <div class="note" role="status" aria-label="Needs attention">
            @for (p of problems(); track p) {
              <div>{{ p }}</div>
            }
          </div>
        }

        <section class="card" aria-label="Jobs">
          <h2><r-icon name="jobs" />Jobs</h2>
          <div class="kf">
            <div><b>{{ i.queue.running }}</b><span>running</span></div>
            <div><b>{{ i.queue.queued }}</b><span>waiting</span></div>
            <div><b>{{ i.queue.succeeded }}</b><span>succeeded, last 24 h</span></div>
            <div><b>{{ i.queue.negative }}</b><span>negative, last 24 h</span></div>
            <div><b>{{ i.queue.failed + i.queue.lost }}</b><span>failed or lost, last 24 h</span></div>
          </div>
        </section>

        <section class="card" aria-label="What runs where">
          <h2><r-icon name="machines" />What runs where</h2>
          <div class="tb">
            <table class="t">
              <thead>
                <tr>
                  <th scope="col">Machine</th>
                  <th scope="col">OS</th>
                  <th scope="col">Part</th>
                  <th scope="col">State</th>
                  <th scope="col">What it does</th>
                  <th scope="col">Running for</th>
                  <th scope="col">Version</th>
                </tr>
              </thead>
              <tbody>
                @for (p of parts(); track $index) {
                  <tr>
                    <td>
                      @if (p.first) {
                        <b>{{ p.machine }}</b>
                        @if (p.address) { <div class="mono sub">{{ p.address }}</div> }
                      }
                    </td>
                    <td>@if (p.first) { {{ p.system }} }</td>
                    <td class="part-name"><r-icon [name]="p.icon" />{{ p.part }}</td>
                    <td><r-state [state]="p.state" [label]="p.label" /></td>
                    <td>{{ p.does }}</td>
                    <td [title]="dateTime(p.since)">{{ lasted(p.since, i.at) }}</td>
                    <td class="mono">{{ p.version }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </section>

        <section class="card" aria-label="Workers">
          <h2><r-icon name="workers" />Workers</h2>
          <div class="tb">
            <table class="t">
              <thead>
                <tr>
                  <th scope="col">Worker</th>
                  <th scope="col">State</th>
                  <th scope="col">Now</th>
                  <th scope="col">Runs</th>
                  <th scope="col">Has</th>
                  <th scope="col">Programs</th>
                  <th scope="col">Reads data from</th>
                </tr>
              </thead>
              <tbody>
                @for (w of i.workers; track w.name) {
                  <tr>
                    <td>{{ w.name }}</td>
                    <td><r-state [state]="w.state" /></td>
                    <td>
                      @if (w.job; as j) {
                        @if (j.dataset_id) {
                          <a [routerLink]="['/datasets', j.dataset_id]">{{ j.pipeline }}</a>
                        } @else {
                          {{ j.pipeline }}
                        }
                        <span class="sub">{{ j.step ? 'after ' + j.step + ', ' : '' }}{{ lasted(j.started_at, i.at) }}</span>
                      } @else if (w.state === 'idle') {
                        <span class="sub">idle for {{ lasted(w.idle_since, i.at) }}</span>
                      }
                    </td>
                    <td>@for (t of w.takes; track t) { <div>{{ t }}</div> }</td>
                    <td>{{ w.cores }} cores{{ w.gpu ? ', GPU' : '' }}</td>
                    <td>@for (p of pairs(w.programs); track p[0]) { <div>{{ p[0] }} <span class="mono">{{ p[1] }}</span></div> }</td>
                    <td class="mono">@for (s of pairs(w.storage); track s[0]) { <div>{{ s[1] }}</div> }</td>
                  </tr>
                } @empty {
                  <tr><td colspan="7" class="sub">No workers.</td></tr>
                }
              </tbody>
            </table>
          </div>
        </section>

        <section class="card" aria-label="Hub">
          <h2><r-icon name="hub" />Hub</h2>
          <dl class="kv">
            <dt>site</dt><dd>{{ i.hub.site }}</dd>
            <dt>machine</dt><dd>{{ machine(i.hub) }}, process {{ i.hub.pid }}</dd>
            @if (i.hub.folder) { <dt>results and logs</dt><dd class="mono">{{ i.hub.folder }}</dd> }
            @if (i.hub.disk; as d) { <dt>disk</dt><dd>{{ bytes(d.free) }} free of {{ bytes(d.total) }}</dd> }
            <dt>database</dt><dd>{{ i.database.name }}{{ i.database.set ? ' on ' + i.database.set : '' }}{{ i.database.size != null ? ', ' + bytes(i.database.size) : '' }}</dd>
            <dt>messages</dt><dd>{{ i.messages.address ? 'Redis: ' + i.messages.address : i.messages.kind }}</dd>
            <dt>starts by itself</dt><dd>{{ i.hub.rules.join(', ') || 'nothing' }}</dd>
            <dt>workers elsewhere</dt><dd>{{ i.hub.workers_at ? 'may join at ' + i.hub.workers_at : 'cannot join: it listens on its own machine only' }}</dd>
          </dl>
        </section>
        @for (s of i.services; track s.name) {
          <section class="card" [attr.aria-label]="s.name">
            <div class="hd">
              <h2><r-icon [name]="serviceIcon(s.name)" />{{ s.name === 'sender' ? 'Sender' : s.name === 'outlet' ? 'Outlet' : s.name }}</h2>
              @if (s.age_s != null) { <span class="sub">last heard from {{ seconds(s.age_s) }} ago</span> }
            </div>
            @if (s.host) {
              <dl class="kv">
                <dt>machine</dt><dd>{{ machine(s) }}, process {{ s.pid }}</dd>
                @for (d of pairs(s.details); track d[0]) {
                  <dt>{{ d[0] }}</dt><dd>{{ isTime(d[1]) ? dateTime(d[1]) : d[1] }}</dd>
                }
              </dl>
            } @else {
              <p class="sub">It has not told this hub that it is running. It may be off, or an older version that does not say.</p>
            }
          </section>
        }
      } @else if (!error()) {
        <p class="sub">Asking the hub…</p>
      }
    </main>
  `,
  styles: `
    dd { overflow-wrap: anywhere; }
    .kf { margin-top: 8px; }
    .part-name { white-space: nowrap; }
  `,
})
export class InfrastructurePage {
  private readonly hub = inject(HUB);
  private readonly tasks = inject(PendingTasks);
  protected readonly now = signal<Infrastructure | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly parts = computed(() => (this.now() ? parts(this.now()!) : []));
  protected readonly problems = computed(() => (this.now() ? problems(this.now()!) : []));
  protected readonly serviceIcon = serviceIcon;
  protected readonly bytes = bytes;
  protected readonly clock = clock;
  protected readonly dateTime = dateTime;

  constructor() {
    const done = this.tasks.add(); // so a test's whenStable waits for the first answer
    void this.ask().finally(done);
    const timer = setInterval(() => {
      if (globalThis.document?.visibilityState !== 'hidden') void this.ask();
    }, AGAIN_MS);
    inject(DestroyRef).onDestroy(() => clearInterval(timer));
  }

  private async ask(): Promise<void> {
    try {
      this.now.set(await this.hub.infrastructure());
      this.error.set(null);
    } catch (e) {
      this.error.set(e instanceof Error ? e.message : String(e));
    }
  }

  /** A machine in a line: its name, address and system, as far as they are known. */
  protected machine(at: { host: string | null; address: string | null; system: string | null }): string {
    return [at.address ? `${at.host} (${at.address})` : at.host, at.system].filter(Boolean).join(', ');
  }

  protected pairs(of: Record<string, string | null>): [string, string][] {
    return Object.entries(of).map(([k, v]) => [k, v ?? '']);
  }

  protected isTime(text: string): boolean {
    return /^\d{4}-\d\d-\d\dT/.test(text);
  }

  protected seconds(s: number): string {
    return s < 90 ? `${Math.max(0, Math.round(s))} s` : longer(s);
  }

  protected lasted(from: string | null, at: string): string {
    const s = between(from, Date.parse(at));
    return s === null ? '' : this.seconds(s);
  }
}

function longer(s: number): string {
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return h < 48 ? `${h} h ${m % 60} min` : `${Math.floor(h / 24)} days`;
}
