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

import { type Puck, sheetDownload, sheetUpload } from '../api/client';
import { fullDate } from '../format';
import { AskedView } from '../groups/asked';
import { HUB } from '../hub';
import { RECORDS, follow } from '../live/follow';
import { together } from '../people/read';
import { said } from './draft';

/** A group's pucks now, its projects, and the way to add to them (sample sheet note, 7). */
@Component({
  selector: 'r-group-samples-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, AskedView],
  template: `
    <main>
      <div class="crumb"><a routerLink="/samples">Samples</a></div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the group’s samples: {{ e }}</p>
      }
      @if (page(); as p) {
        <div class="hd">
          <h1>Samples of {{ p.group.group_name }}</h1>
          <span class="acts">
            <a class="btn main" [routerLink]="['/groups', id(), 'pucks', 'new']">New puck</a>
            <a class="btn" [routerLink]="['/groups', id(), 'samples', 'upload']">Upload a sheet</a>
            <a class="btn" [href]="download()" download>Download as a sheet</a>
          </span>
        </div>
        <p class="sub"><a [routerLink]="['/groups', id()]">The group and its members</a></p>
        <r-asked [changes]="p.asked" (ended)="reread()" />
        <div class="pucks">
          @for (puck of p.now.draft.pucks; track puck.name) {
            <section class="card" [attr.aria-label]="'Puck ' + puck.name">
              <div class="hd">
                <h2><a [routerLink]="['/groups', id(), 'pucks', puck.name]">{{ puck.name }}</a></h2>
                <span class="sub">{{ puck.samples.length }} of {{ p.now.positions }}</span>
              </div>
              <ol>
                @for (s of puck.samples; track s.id) {
                  <li [value]="s.position"><span>{{ said(s.values['sample_name']) }}</span></li>
                }
              </ol>
              <p class="sub">{{ projects(puck) }}</p>
            </section>
          }
        </div>
        @if (!p.now.draft.pucks.length) {
          <p class="card sub">No pucks yet. Fill one here, or upload a sheet.</p>
        }
        @if (p.now.unplaced.length) {
          <section class="card" aria-label="Samples in no position">
            <h2>In no position of a puck</h2>
            <div class="tb"><table class="t">
              <thead><tr><th scope="col">Sample</th><th scope="col">Project</th><th scope="col">Puck</th><th scope="col">Position</th></tr></thead>
              <tbody>
                @for (s of p.now.unplaced; track s.sample_id) {
                  <tr><td class="name">{{ s.sample_name }}</td><td class="name">{{ s.project_name }}</td><td>{{ s.puck_name }}</td><td>{{ s.puck_pos }}</td></tr>
                }
              </tbody>
            </table></div>
          </section>
        }
        <div class="g2">
          <section class="card" aria-label="Projects">
            <div class="hd"><h2>Projects</h2><a [routerLink]="['/groups', id(), 'projects', 'new']">New project</a></div>
            <ul class="plain">
              @for (r of p.now.draft.projects; track r.id) {
                <li class="name"><a [routerLink]="['/projects', r.id]">{{ said(r.values['project_name']) }}</a></li>
              } @empty { <li class="sub">None yet.</li> }
            </ul>
          </section>
          <section class="card" aria-label="Uploaded sheets">
            <div class="hd"><h2>Uploaded sheets</h2><a [href]="blank()" download>Blank sheet</a></div>
            <ul class="plain">
              @for (u of p.uploads; track u.upload_id) {
                <li class="name"><a [href]="sheet(u.upload_id)" download>{{ u.name }}</a>&ngsp;<span class="sub">{{ when(u.at) }} · {{ counts(u.counts) }}</span></li>
              } @empty { <li class="sub">None yet.</li> }
            </ul>
          </section>
        </div>
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    .acts { display: flex; flex-wrap: wrap; gap: 8px; }
    .pucks { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 280px), 1fr)); gap: 0 16px; }
    ol { columns: 2; margin: 0 0 8px; padding-left: 22px; font-size: 13px; } li { overflow-wrap: anywhere; }
    .name { overflow-wrap: anywhere; }
  `,
})
export class GroupSamplesPage {
  /** The group's id. */
  readonly id = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly followed = follow(async () => {
    const id = this.id();
    const uploads = this.hub.sheetUploads(id);
    const { data, seq } = await together(
      this.hub.group(id),
      this.hub.sheetNow(id),
      this.hub.changeRequests({ group_id: id }),
    );
    const asked = data[2].filter((c) => ['sample', 'project'].includes(c.record));
    return { data: { group: data[0], now: data[1], asked, uploads: await uploads }, seq };
  }, RECORDS);
  protected readonly page = computed(() => {
    const got = this.followed.data();
    return got?.group.group_id === this.id() ? got : null;
  });
  protected readonly error = this.followed.error;
  protected readonly download = computed(() => sheetDownload(this.id()));
  protected readonly blank = computed(() => sheetDownload(this.id(), true));
  protected readonly said = said;
  protected readonly when = fullDate;

  constructor() {
    effect(() => {
      this.id();
      untracked(() => this.followed.restart());
    });
  }

  protected reread(): void {
    this.followed.restart();
  }

  protected sheet(upload: string): string {
    return sheetUpload(this.id(), upload);
  }

  protected projects(puck: Puck): string {
    const names = puck.samples.map((s) => said(s.values['project_name'])).filter(Boolean);
    return [...new Set(names)].join(', ');
  }

  /** `{"samples create": 16}` as "16 samples new". */
  protected counts(all: Record<string, number>): string {
    const words: Record<string, string> = {
      create: 'new',
      change: 'changed',
      retire: 'retired',
      set_aside: 'set aside',
    };
    return Object.entries(all)
      .map(([what, n]) => {
        const [kind, action] = what.split(' ');
        return `${n} ${n === 1 ? kind.replace(/s$/, '') : kind} ${words[action] ?? action}`;
      })
      .join(', ');
  }
}
