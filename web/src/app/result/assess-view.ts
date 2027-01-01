import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { fixed } from '../format';
import type { Assess1, Candidate, KnownStructure1 } from './assess1';

const REASONS: Record<string, string> = {
  no_known_structure: 'No known structure fits',
  too_few_reflections: 'Too few reflections',
};

/** What a candidate is called. */
export function candidateName(c: Candidate): string {
  if (c.source === 'pdb') return c.entry ?? 'PDB entry';
  return c.origin ? `your group’s model, from ${c.origin}` : 'your group’s earlier model';
}

/** The page's heading: "May be Thaumatin I (1LR2)". */
export function assessTitle(summary: Assess1): string {
  if (summary.negative) return REASONS[summary.negative.reason] ?? `Other (${summary.negative.reason})`;
  const c = chosenOf(summary.known_structure);
  if (!c) return 'Assessment';
  const name = candidateName(c);
  return c.protein ? `May be ${c.protein} (${name})` : `May be ${name}`;
}

export function chosenOf(k?: KnownStructure1 | null): Candidate | null {
  return k?.chosen == null ? null : (k.candidates?.[k.chosen] ?? null);
}

export function lookedIn(k: KnownStructure1): string {
  if (k.looked_in === 'own') return 'your group’s earlier results';
  if (k.looked_in === 'search') return 'the PDB, by its search service';
  return `the PDB${k.table_date ? `, as of ${k.table_date}` : ''}`;
}

/**
 * The `assess/1` view: the structures of the crystal's cell, and how each one's
 * intensities compare with the data's. The fit that follows says whether it is right.
 */
@Component({
  selector: 'r-assess-view',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = summary();
    @if (s.negative; as n) {
      <p class="note" role="status">{{ n.message }}</p>
    }
    @if (s.known_structure; as k) {
      @if (chosen(); as c) {
        <div class="kf" style="margin-top: 12px">
          <div><b>{{ name(c) }}</b><span>{{ c.protein ?? 'chosen' }}</span></div>
          <div><b>{{ num(c.correlation, 2) }}</b><span>correlation of the intensities</span></div>
        </div>
        @if (!k.clear) {
          <p class="note" role="status">
            <b>Not a clear match.</b> Judge it by the R-free of the fit made with its model.
          </p>
        }
      }
    }
    <ng-content />
    @if (s.known_structure; as k) {
      <section class="card" aria-label="Known structures compared">
        <h2>Known structures compared</h2>
        <p class="sub">
          From {{ where(k) }}@if (k.within != null) {, cell edges within {{ num(k.within * 100, 0) }}%}.
          A correlation near 0 is another molecule in the same cell.
        </p>
        @if (k.candidates?.length) {
          <div class="tb">
            <table class="t">
              <thead>
                <tr>
                  <th scope="col">Structure</th>
                  <th scope="col">Protein</th>
                  <th scope="col" class="n">Correlation</th>
                  <th scope="col" class="n">Cell differs (%)</th>
                  <th scope="col" class="hs">Space group</th>
                  <th scope="col" class="hs">Indexing</th>
                </tr>
              </thead>
              <tbody>
                @for (c of k.candidates; track $index) {
                  <tr>
                    <td>{{ name(c) }}</td>
                    <td>{{ c.protein }}</td>
                    <td class="n">{{ c.correlation != null ? num(c.correlation, 2) : (c.problem ?? 'not compared') }}</td>
                    <td class="n">{{ c.cell_difference != null ? num(c.cell_difference * 100, 1) : '' }}</td>
                    <td class="hs">{{ c.space_group }}</td>
                    <td class="hs mono">{{ c.indexing }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
      </section>
      @if (chosen()) {
        <section class="card" aria-label="Its model">
          <h2>Its model</h2>
          <dl class="kv">
            <dt>Taken out</dt>
            <dd>{{ k.removed?.length ? k.removed!.join(', ') : 'nothing' }}</dd>
            <dt>Its waters</dt>
            <dd>{{ k.waters_kept ? 'kept' : 'taken out' }}</dd>
          </dl>
        </section>
      }
    }
  `,
  styles: `
    dd { overflow-wrap: anywhere; }
  `,
})
export class AssessView {
  readonly summary = input.required<Assess1>();
  protected readonly chosen = computed(() => chosenOf(this.summary().known_structure));
  protected readonly name = candidateName;
  protected readonly where = lookedIn;
  protected readonly num = fixed;
}
