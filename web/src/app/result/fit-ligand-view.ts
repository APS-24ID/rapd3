import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { count, fixed } from '../format';
import {
  type BeforeAfter,
  type Blob,
  FIT_NEGATIVE,
  type FitLigand1,
  type FreeSet,
} from './fit-ligand1';

/** The page's heading: "R 0.194 · R-free 0.202". */
export function fitTitle(summary: FitLigand1): string {
  const r = summary.refinement;
  if (summary.negative) return fitReason(summary.negative.reason);
  if (r?.r_free.after == null) return 'Model fit';
  return `R ${fixed(r.r_work.after, 3)} · R-free ${fixed(r.r_free.after, 3)}`;
}

export function fitReason(reason: string): string {
  return FIT_NEGATIVE[reason] ?? `Other (${reason})`;
}

/** Where the free set came from, which decides how R-free reads. */
export function freeSetText(f: FreeSet): string {
  if (f.kind === 'fresh') return 'the reduction’s own, not matched to the model';
  const parts = [`reference ${f.file_name}`];
  if (f.copied != null) parts.push(`${count(f.copied)} flags copied`);
  if (f.extended) parts.push(`${count(f.extended)} added`);
  if (f.indexing === 'checked') parts.push('indexing checked');
  if (f.indexing === 'reindexed') parts.push(`reindexed ${f.reindexed} to match the data`);
  if (f.indexing === 'unchecked') parts.push('its indexing could not be checked');
  return parts.join(', ');
}

/**
 * The `fit-ligand/1` view (web design, 5.7): the refinement, the free set behind its
 * R-free, and the density the model does not explain. It gives no verdict on binding.
 */
@Component({
  selector: 'r-fit-ligand-view',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = summary();
    @if (s.negative; as n) {
      <p class="note" role="status"><b>{{ reason(n.reason) }}:</b> {{ n.message }}</p>
    }
    @if (s.refinement; as r) {
      <div class="kf" style="margin-top: 12px">
        <div><b>{{ num(r.r_free.after, 3) }}</b><span>R-free{{ was(r.r_free) }}</span></div>
        <div><b>{{ num(r.r_work.after, 3) }}</b><span>R{{ was(r.r_work) }}</span></div>
        @if (r.d_high != null) { <div><b>{{ num(r.d_high, 2) }} Å</b><span>resolution</span></div> }
        <div><b>{{ blobs().length }}</b><span>unmodelled blobs</span></div>
      </div>
    }
    @if (s.free_set?.kind === 'fresh') {
      <p class="note" role="status">
        <b>Free set not matched to the model.</b> R-free may read too low: the model may have been refined
        against reflections that are now in the free set.
      </p>
    }
    <div class="g2">
      @if (s.refinement) {
        <section class="card" aria-label="Unmodelled blobs">
          <h2>Unmodelled blobs</h2>
          @if (blobs().length) {
            <div class="tb">
              <table class="t">
                <thead>
                  <tr>
                    <th scope="col" class="n">#</th>
                    <th scope="col" class="n">Score</th>
                    <th scope="col" class="n">Peak (σ)</th>
                    <th scope="col" class="n">Volume (Å³)</th>
                    <th scope="col">Nearest</th>
                    <th scope="col" class="n hs">x, y, z (Å)</th>
                  </tr>
                </thead>
                <tbody>
                  @for (b of blobs(); track $index) {
                    <tr>
                      <td class="n">{{ $index + 1 }}</td>
                      <td class="n">{{ num(b.score, 1) }}</td>
                      <td class="n">{{ num(b.peak_sigma, 1) }}</td>
                      <td class="n">{{ num(b.volume, 0) }}</td>
                      <td>{{ nearest(b) }}</td>
                      <td class="n hs">{{ place(b) }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
            <p class="sub" style="margin: 8px 0 0">No verdict on binding: judge from the density.</p>
          } @else {
            <p class="sub">No unmodelled density above the threshold.</p>
          }
        </section>
      }
      <section class="card" aria-label="Model and refinement">
        <h2>Model and refinement</h2>
        <dl class="kv">
          @if (s.model; as m) {
            <dt>Model</dt><dd>{{ m.file_name }}</dd>
            <dt>Placed by</dt>
            <dd>{{ m.placement === 'rigid_body' ? 'rigid body' : 'molecular replacement' }} <span class="sub">({{ m.program }})</span></dd>
          }
          @if (s.free_set; as f) { <dt>Free set</dt><dd>{{ freeSet(f) }}</dd> }
          @if (s.refinement; as r) {
            <dt>Refined with</dt><dd>{{ r.program }} {{ r.version }}{{ r.cycles != null ? ', ' + r.cycles + ' cycles' : '' }}</dd>
            @if (r.rmsd_bonds != null) { <dt>RMSD bonds</dt><dd>{{ num(r.rmsd_bonds, 3) }} Å</dd> }
            @if (r.rmsd_angles != null) { <dt>RMSD angles</dt><dd>{{ num(r.rmsd_angles, 2) }}°</dd> }
          }
        </dl>
      </section>
    </div>
  `,
  styles: `
    dd { overflow-wrap: anywhere; }
  `,
})
export class FitLigandView {
  readonly summary = input.required<FitLigand1>();
  protected readonly blobs = computed(() => this.summary().blobs ?? []);

  protected readonly reason = fitReason;
  protected readonly freeSet = freeSetText;
  protected readonly num = fixed;

  protected was(r: BeforeAfter): string {
    return r.before != null ? `, from ${fixed(r.before, 3)}` : '';
  }

  protected nearest(b: Blob): string {
    return (b.nearest ?? []).map((r) => `${r.name} ${r.chain}${r.number} ${fixed(r.distance, 1)} Å`).join(', ');
  }

  protected place(b: Blob): string {
    return b.position.map((v) => fixed(v, 1)).join(', ');
  }
}
