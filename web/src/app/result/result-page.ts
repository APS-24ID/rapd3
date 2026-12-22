import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  PendingTasks,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { type FileRef, type ResultContext, type ResultDocument, resultFile } from '../api/client';
import { masterKey } from '../datasets/datasets-state';
import { bytes, clock, dateTime, fileName, images, seconds, shortHash } from '../format';
import { HUB, LiveMark } from '../hub';
import { StateChip } from '../ui/state-chip';
import { type Block, BlockView } from './blocks';
import { CharacteriseView, characteriseTitle } from './characterise-view';
import type { Characterise1 } from './characterise1';
import { FitLigandView, fitTitle } from './fit-ligand-view';
import type { FitLigand1 } from './fit-ligand1';
import { ReduceView, reduceTitle } from './reduce-view';
import type { Reduce1 } from './reduce1';

/**
 * A result (web design, 5.5): the question's view of its summary, the pipeline's
 * display blocks in its order, the files by role, and how it was made. A result
 * never changes once made, so the page reads it once and follows no stream.
 */

interface Program {
  name: string;
  version: string | null;
  command: string[];
}

interface Provenance {
  request?: {
    requester?: { kind?: string; id?: string };
    at?: string;
    pipeline?: string;
    settings?: Record<string, unknown>;
    settings_given?: Record<string, unknown>;
  };
  execution?: {
    pipeline?: string;
    pipeline_version?: string;
    rapd3_version?: string;
    worker?: { id?: string; host?: string | null };
    started?: string;
    ended?: string;
    programs?: Program[];
    conversions?: { role: string; name: string; native: { name: string; format: string }; by: { kind: string; program?: string; function?: string } }[];
    natives?: { name: string; size: number }[];
  };
  lineage?: string[];
  inputs?: Record<string, unknown>[];
  input_hash?: string;
}

/** The view of each summary version this site knows: a new question is a contract release. */
const VIEWS: Record<string, { title: (summary: never) => string }> = {
  'reduce/1': { title: reduceTitle },
  'characterise/1': { title: characteriseTitle },
  'fit-ligand/1': { title: fitTitle },
};

/** Roles in the order people look for them. */
const ROLE_ORDER = ['merged', 'unmerged', 'model', 'map_coefficients', 'integrated', 'report', 'log', 'other'];

@Component({
  selector: 'r-result-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateChip, ReduceView, CharacteriseView, FitLigandView, BlockView],
  template: `
    <main>
      <p class="crumb">
        <a routerLink="/datasets">Datasets</a>
        @if (context()?.dataset; as d) {
          › <a [routerLink]="['/datasets', d.dataset_id]">{{ datasetName() }}</a>
        }
        › {{ pipeline() || 'result' }} result
      </p>
      @if (error(); as e) {
        <p class="note problem" role="alert">{{ e }}</p>
      }
      @if (context()?.result?.superseded_by; as by) {
        <p class="note problem" role="alert">This result was wrong. <a [routerLink]="['/results', by]">Another</a> corrects it.</p>
      }
      @if (context()?.result?.supersedes; as wrong) {
        <p class="note">This result corrects <a [routerLink]="['/results', wrong]">an earlier one</a> that was wrong.</p>
      }
      @if (doc(); as r) {
        <div class="hd">
          <h1>{{ title() }}</h1>
          <span class="act">
            <r-state [state]="outcome()" />
            @if (merged(); as m) {
              <a class="btn p" [href]="href(m)" download>Download {{ m.name }}</a>
            }
          </span>
        </div>
        <p class="sub" style="margin: 2px 0 0">
          {{ pipeline() }}{{ context()?.job?.standard ? ', standard' : '' }}
          @if (ended()) {
            · finished {{ when(ended()) }}
          }
          @if (took() != null) {
            in {{ secs(took()) }}
          }
          · <span class="mono">{{ r.result_id }}</span>
        </p>

        @switch (r.summary_version) {
          @case ('reduce/1') {
            <r-reduce-view [summary]="reduce()" />
          }
          @case ('characterise/1') {
            <r-characterise-view [summary]="characterise()" />
          }
          @case ('fit-ligand/1') {
            <r-fit-ligand-view [summary]="fit()" />
          }
          @default {
            <p class="note">This site has no view of a {{ r.summary_version }} summary yet. Its display blocks, files and provenance follow.</p>
          }
        }

        @for (run of blockRuns(); track $index) {
          @if (run.length > 1) {
            <div class="plot-grid">
              @for (b of run; track $index) {
                <r-block [block]="b" />
              }
            </div>
          } @else {
            <r-block [block]="run[0]" />
          }
        }

        <section class="card" aria-label="Files">
          <h2>Files</h2>
          <div class="tb">
            <table class="t">
              <thead>
                <tr>
                  <th scope="col">Role</th>
                  <th scope="col">File</th>
                  <th scope="col" class="n">Size</th>
                  <th scope="col" class="hs">sha256</th>
                  <th scope="col"></th>
                </tr>
              </thead>
              <tbody>
                @for (f of files(); track f.name) {
                  <tr>
                    <td>{{ f.role }}@if (f.label) { <span class="sub">({{ f.label }})</span>}</td>
                    <td class="mono">{{ f.name }}</td>
                    <td class="n">{{ size(f.size) }}</td>
                    <td class="hs mono" [title]="f.sha256">{{ short(f.sha256) }}</td>
                    <td>
                      @if (f.role === 'log') {
                        <button class="link" type="button" (click)="toggleLog(f)" [attr.aria-expanded]="log()?.name === f.name">
                          {{ log()?.name === f.name ? 'Hide' : 'View' }}
                        </button>
                        ·
                      }
                      <a [href]="href(f)" download>Download</a>
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
          @if (log(); as l) {
            <div class="hd" style="margin-top: 12px">
              <h3 style="margin: 0">{{ l.name }}</h3>
              @if (l.cut) {
                <span class="sub">the last {{ size(l.text.length) }}; download it for the whole</span>
              }
            </div>
            <pre class="log" tabindex="0">{{ l.text }}</pre>
          }
        </section>

        <section class="card" aria-label="How it was made">
          <h2>How it was made</h2>
          <dl class="kv">
            <dt>Pipeline</dt>
            <dd>
              {{ prov().execution?.pipeline }} {{ prov().execution?.pipeline_version }}
              @if (programs()) {
                with {{ programs() }}
              }
              @if (prov().execution?.rapd3_version) {
                <span class="sub">· rapd3 {{ prov().execution?.rapd3_version }}</span>
              }
            </dd>
            <dt>Settings</dt>
            <dd>
              {{ settingsGiven() || 'defaults' }}
              @if (settings()) {
                <details>
                  <summary>All settings, after defaults</summary>
                  <span class="mono">{{ settings() }}</span>
                </details>
              }
            </dd>
            <dt>Ran on</dt>
            <dd>{{ ranOn() }}</dd>
            <dt>Asked by</dt>
            <dd>{{ askedBy() }} <span class="sub">at {{ when(prov().request?.at) }}</span></dd>
            @for (i of inputs(); track $index) {
              <dt>{{ $first ? (inputs().length > 1 ? 'Inputs' : 'Input') : '' }}</dt>
              <dd>
                @if (i.dataset) {
                  <a [routerLink]="['/datasets', i.dataset]" class="mono">{{ i.text }}</a>{{ i.more }}
                } @else {
                  {{ i.text }}<span class="sub">{{ i.more }}</span>
                }
              </dd>
            }
            @if (r.supersedes) {
              <dt>Supersedes</dt>
              <dd><a [routerLink]="['/results', r.supersedes]" class="mono">{{ r.supersedes }}</a></dd>
            }
            <dt>Record hash</dt>
            <dd class="mono" [title]="r.record_hash">{{ short(r.record_hash) }}</dd>
            <dt>Input hash</dt>
            <dd class="mono" [title]="prov().input_hash ?? ''">{{ short(prov().input_hash) }}</dd>
            <dt>Ledger</dt>
            <dd>
              @if (context()?.ledger; as l) {
                entry {{ l.seq.toLocaleString() }} <span class="sub">· {{ when(l.time) }}</span>
              } @else {
                not entered yet
              }
            </dd>
          </dl>
          @if (programRuns().length) {
            <details style="margin-top: 10px">
              <summary>Commands run ({{ programRuns().length }})</summary>
              <ol class="cmds">
                @for (p of programRuns(); track $index) {
                  <li class="mono">{{ p.command.join(' ') }}</li>
                }
              </ol>
            </details>
          }
          <p style="margin: 10px 0 0">
            <button class="btn" type="button" (click)="showVerify.set(!showVerify())" [attr.aria-expanded]="showVerify()">
              {{ showVerify() ? 'Hide' : 'Show' }} verify command
            </button>
          </p>
          @if (showVerify()) {
            <p class="sub" style="margin: 8px 0 4px">Recomputes the hashes back to the data and checks this result’s place in the ledger:</p>
            <pre class="log cmd">rapd3 verify {{ r.result_id }}</pre>
          }
        </section>
      } @else if (!error()) {
        <p class="sub">Reading…</p>
      }
    </main>
  `,
  styles: `
    .plot-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 0 14px; align-items: start; }
    .plot-grid > r-block { display: block; min-width: 0; }
    .act { display: inline-flex; gap: 10px; align-items: center; }
    .btn.p { background: var(--run); border-color: var(--run); color: #fff; }
    .btn.p:hover { text-decoration: none; }
    .link { background: none; border: 0; padding: 0; color: var(--link); font: inherit; cursor: pointer; }
    .log { margin: 8px 0 0; padding: 10px 12px; background: var(--soft); border-radius: 6px; max-height: 480px; overflow: auto; font: 12px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
    .cmd { max-height: none; }
    .cmds { margin: 6px 0 0; padding-left: 22px; }
    .cmds li { padding: 2px 0; overflow-wrap: anywhere; }
    details summary { cursor: pointer; color: var(--link); }
    details .mono { display: block; margin-top: 4px; overflow-wrap: anywhere; }
  `,
})
export class ResultPage {
  readonly id = input.required<string>();

  private readonly hub = inject(HUB);
  private readonly tasks = inject(PendingTasks);
  private reading = 0;

  protected readonly doc = signal<ResultDocument | null>(null);
  protected readonly context = signal<ResultContext | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly log = signal<{ name: string; text: string; cut: boolean } | null>(null);
  protected readonly showVerify = signal(false);

  protected readonly when = dateTime;
  protected readonly secs = seconds;
  protected readonly size = bytes;
  protected readonly short = shortHash;

  protected readonly prov = computed(() => (this.doc()?.provenance ?? {}) as Provenance);
  protected readonly reduce = computed(() => (this.doc()?.summary ?? {}) as Reduce1);
  protected readonly characterise = computed(() => (this.doc()?.summary ?? {}) as Characterise1);
  protected readonly fit = computed(() => (this.doc()?.summary ?? {}) as FitLigand1);
  protected readonly blocks = computed(() => (this.doc()?.blocks ?? []) as unknown as Block[]);
  /** The blocks in order, plots that follow one another together: they share a grid. */
  protected readonly blockRuns = computed(() => plotRuns(this.blocks()));
  protected readonly outcome = computed(
    () => this.context()?.result.outcome ?? (this.doc()?.summary['negative'] ? 'negative' : 'succeeded'),
  );
  protected readonly pipeline = computed(() => this.prov().execution?.pipeline ?? this.context()?.job?.pipeline ?? '');
  protected readonly ended = computed(() => this.prov().execution?.ended ?? null);
  protected readonly took = computed(() => {
    const e = this.prov().execution;
    if (!e?.started || !e.ended) return null;
    const s = (Date.parse(e.ended) - Date.parse(e.started)) / 1000;
    return Number.isFinite(s) ? s : null;
  });

  protected readonly title = computed(() => {
    const r = this.doc();
    if (!r) return 'Result';
    const view = VIEWS[r.summary_version];
    return view ? view.title(r.summary as never) : `${r.question} result`;
  });

  protected readonly datasetName = computed(() => {
    const d = this.context()?.dataset;
    return d ? fileName(masterKey(d)) || d.dataset_id : '';
  });

  protected readonly files = computed(() =>
    [...(this.doc()?.files ?? [])].sort((a, b) => rank(a.role) - rank(b.role)),
  );
  protected readonly merged = computed(() => this.files().find((f) => f.role === 'merged') ?? null);

  protected readonly programRuns = computed(() => this.prov().execution?.programs ?? []);
  /** Each program once, with its version: "mxi 1.3.6". */
  protected readonly programs = computed(() => {
    const seen = new Map<string, string>();
    for (const p of this.programRuns()) seen.set(`${p.name} ${p.version ?? ''}`.trim(), '');
    return [...seen.keys()].join(', ');
  });

  protected readonly settingsGiven = computed(() => settingsText(this.prov().request?.settings_given));
  protected readonly settings = computed(() => settingsText(this.prov().request?.settings));

  protected readonly worker = computed(() => {
    const w = this.prov().execution?.worker;
    if (!w?.id) return this.context()?.job?.worker ?? '';
    return w.host && w.host !== w.id ? `${w.id} (${w.host})` : w.id;
  });

  protected readonly ranOn = computed(() => {
    const e = this.prov().execution;
    const attempt = this.context()?.job?.attempt;
    return [
      this.worker(),
      attempt != null ? `attempt ${attempt}` : '',
      e?.started ? `${clock(e.started)}–${clock(e.ended)}` : '',
    ]
      .filter(Boolean)
      .join(', ');
  });

  protected readonly askedBy = computed(() => {
    // People are named by record id only; names come from the people records in M2.
    const r = this.prov().request?.requester;
    if (!r) return '';
    const kinds: Record<string, string> = { person: 'person', rule: 'rule', agent: 'agent', system: 'rapd3' };
    return `${kinds[r.kind ?? ''] ?? r.kind} ${r.id ?? ''}`.trim();
  });

  protected readonly inputs = computed(() =>
    (this.prov().inputs ?? []).map((i) => {
      switch (i['kind']) {
        case 'dataset': {
          const files = Array.isArray(i['files']) ? i['files'].length : 0;
          return {
            dataset: String(i['dataset_id']),
            text: fileName(String(i['master'] ?? '')),
            more: `, images ${images(i['first'] as number, i['last'] as number)}, ${files} file${files === 1 ? '' : 's'} hashed`,
          };
        }
        case 'result':
          return { dataset: null, text: `the ${i['role']} file of job ${i['job_id']}`, more: ` · record hash ${shortHash(String(i['record_hash'] ?? ''))}` };
        case 'project_file':
          return { dataset: null, text: `${i['name']} of project ${i['project_id']}`, more: '' };
        default:
          return { dataset: null, text: String(i['kind'] ?? 'an input'), more: '' };
      }
    }),
  );

  constructor() {
    inject(LiveMark).live.set(null);
    effect(() => {
      const id = this.id();
      untracked(() => void this.tasks.run(() => this.read(id)));
    });
  }

  protected href(f: FileRef): string {
    return resultFile(this.doc()?.result_id ?? this.id(), f.name);
  }

  protected toggleLog(f: FileRef): void {
    if (this.log()?.name === f.name) {
      this.log.set(null);
      return;
    }
    const id = this.doc()?.result_id ?? this.id();
    void this.tasks.run(async () => {
      try {
        const text = await this.hub.resultText(id, f.name);
        const cut = text.length > LOG_SHOWN;
        this.log.set({ name: f.name, text: cut ? text.slice(-LOG_SHOWN) : text, cut });
      } catch (error) {
        this.log.set({ name: f.name, text: `Could not read it: ${error instanceof Error ? error.message : error}`, cut: false });
      }
    });
  }

  private async read(id: string): Promise<void> {
    const mine = ++this.reading;
    this.doc.set(null);
    this.context.set(null);
    this.log.set(null);
    try {
      const [doc, context] = await Promise.all([this.hub.result(id), this.hub.resultContext(id)]);
      if (mine !== this.reading) return;
      this.doc.set(doc);
      this.context.set(context);
      this.error.set(null);
    } catch (error) {
      if (mine !== this.reading) return;
      this.error.set(error instanceof Error ? error.message : String(error));
    }
  }
}

/** The most of a log the page shows: its end, where a failure is. */
const LOG_SHOWN = 200_000;

function rank(role: string): number {
  const i = ROLE_ORDER.indexOf(role);
  return i < 0 ? ROLE_ORDER.length : i;
}

/** Settings as `name value` pairs; empty when none. */
export function settingsText(settings: Record<string, unknown> | undefined): string {
  return Object.entries(settings ?? {})
    .map(([k, v]) => `${k} ${v === null ? 'none' : typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
    .join(' · ');
}

/** Blocks in their order, in runs: each run of plots together, every other block alone. */
export function plotRuns(blocks: Block[]): Block[][] {
  const runs: Block[][] = [];
  for (const b of blocks) {
    const last = runs.at(-1);
    if (b.type === 'plot' && last && last[0].type === 'plot') last.push(b);
    else runs.push([b]);
  }
  return runs;
}
