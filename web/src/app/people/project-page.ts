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

import { type Project, projectFile } from '../api/client';
import { bytes, fullDate } from '../format';
import { AskedView } from '../groups/asked';
import { HUB } from '../hub';
import { EVERYTHING, RECORDS, follow } from '../live/follow';
import { DATASETS_PAGE, SAMPLES_MOST, groupNames, together } from './read';
import { AddFile } from './add-file';
import { WorkView } from './work';

/** What is known of a project's target and wanted of its data, in words; what was not given is left out. */
export function facts(p: Project): [string, string][] {
  const c = p.unit_cell;
  const all: [string, string | null][] = [
    ['Status', p.status.toLowerCase()],
    ['Priority', p.project_priority === null ? null : String(p.project_priority)],
    ['PDB codes', p.pdbs.join(', ')],
    ['Ligand', p.ligand],
    ['Anomalous scatterer', p.element],
    ['Space group', p.spacegroup],
    ['Unit cell', c && `${c.a}, ${c.b}, ${c.c} Å; ${c.alpha}, ${c.beta}, ${c.gamma}°`],
    ['Minimum resolution', p.min_res === null ? null : `${p.min_res} Å`],
    ['Resolution wanted', p.required_res === null ? null : `${p.required_res} Å`],
    ['Collection', p.collection_type?.toLowerCase() ?? null],
    ['Strategy', p.collection_strategy?.toLowerCase() ?? null],
    ['Energy', p.collection_energy == null ? null : `${p.collection_energy} eV`],
    ['Structure solution', p.structure_solution_type?.toLowerCase() ?? null],
    ['Processing', p.processingToggle ? null : 'switched off'],
    ['Solving structures', p.structureSolutionToggle ? null : 'switched off'],
    ['Comments', p.comments],
  ];
  return all.filter((f): f is [string, string] => !!f[1]);
}

/** A project: its target, files, samples, and datasets across sessions (web design, 5.10). */
@Component({
  selector: 'r-project-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, WorkView, AddFile, AskedView],
  template: `
    <main>
      <div class="crumb"><a routerLink="/projects">Projects</a></div>
      @if (error(); as e) {
        <p class="note problem" role="alert">Could not read the project: {{ e }}</p>
      }
      @if (page(); as p) {
        <h1>
          {{ p.project.project_name }}
          @if (p.project.retired) { <span class="chip tag">retired</span> }
          @else { <a class="btn" [routerLink]="['/projects', id(), 'edit']">Edit</a> }
        </h1>
        <r-asked [changes]="p.asked" (ended)="reread()" />
        <div class="g2">
          <section class="card" aria-label="About">
            <dl class="kv">
              <dt>Group</dt>
              <dd>
                <a [routerLink]="['/groups', p.project.group_id]">{{ p.groups.get(p.project.group_id) ?? p.project.group_id }}</a>
                · <a [routerLink]="['/groups', p.project.group_id, 'samples']">its pucks and samples</a>
              </dd>
              @for (f of facts(); track f[0]) { <dt>{{ f[0] }}</dt><dd class="said">{{ f[1] }}</dd> }
            </dl>
            @for (s of p.project.protein_seq; track $index) {
              <h3>Sequence{{ p.project.protein_seq.length > 1 ? ' ' + ($index + 1) : '' }}</h3>
              <div class="mono seq">{{ s }}</div>
            }
          </section>
          <section class="card" aria-label="Files">
            <h2>Files</h2>
            @for (f of p.files; track f.name) {
              <div class="file">
                <a [href]="href(f.name)" download>{{ f.name }}</a>
                <span class="sub">
                  {{ f.kind.replace('_', ' ') }}{{ f.goes_with ? ' for ' + f.goes_with : '' }} · {{ size(f.size) }} · {{ when(f.added) }}
                </span>
              </div>
            } @empty {
              <p class="sub">No models or free sets yet.</p>
            }
            <r-add-file [project]="id()" [files]="p.files" (added)="reread()" />
          </section>
        </div>
        <r-work [work]="p" [address]="['/projects', id()]" [before]="before()" [beamlines]="true" />
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    .said { overflow-wrap: anywhere; white-space: pre-line; }
    .seq { overflow-wrap: anywhere; max-height: 160px; overflow-y: auto; }
    .file { padding: 5px 0; overflow-wrap: anywhere; }
  `,
})
export class ProjectPage {
  readonly id = input.required<string>();
  /** Datasets after this one, newest first. */
  readonly before = input<string | undefined>();

  private readonly hub = inject(HUB);
  private readonly followed = follow(async () => {
    const id = this.id();
    const { data, seq } = await together(
      this.hub.project(id),
      this.hub.projectFiles(id),
      this.hub.samples({ project_id: id, limit: SAMPLES_MOST }),
      this.hub.processingPage({ project_id: id, before: this.before(), limit: DATASETS_PAGE }),
      this.hub.changeRequests({ record_id: id }),
    );
    const [project, files, samples, processing, asked] = data;
    return {
      data: {
        project,
        files,
        asked,
        groups: await groupNames(this.hub, [project]),
        samples: samples.samples,
        moreSamples: samples.next !== null,
        ...processing,
      },
      seq,
    };
  }, [...EVERYTHING, ...RECORDS]);
  /** Only the project asked for: never the one before it, while that one is read. */
  protected readonly page = computed(() => {
    const got = this.followed.data();
    return got?.project.project_id === this.id() ? got : null;
  });
  protected readonly error = this.followed.error;
  protected readonly facts = computed(() => {
    const p = this.page();
    return p ? facts(p.project) : [];
  });
  protected readonly when = fullDate;
  protected readonly size = bytes;

  constructor() {
    effect(() => {
      this.id();
      this.before();
      untracked(() => this.followed.restart());
    });
  }

  protected reread(): void {
    this.followed.restart();
  }

  protected href(name: string): string {
    return projectFile(this.id(), name);
  }
}
