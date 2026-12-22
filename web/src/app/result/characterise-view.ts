import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { count, fixed } from '../format';
import {
  CHARACTERISE_NEGATIVE,
  type Characterise1,
  type LatticeChoice,
  latticeWords,
} from './characterise1';
import type { Cell } from './reduce1';

/**
 * The `characterise/1` view (ADR 0018): what a snapshot shows of a crystal. Read
 * from the summary alone, so any characterise pipeline shows the same figures.
 */

/** The page's heading: the lattice and its cell, "tP · 57.7 57.7 149.8 Å". */
export function characteriseTitle(summary: Characterise1): string {
  const l = summary.lattice?.lattice;
  if (l) return `${l.lattice} · ${edges(l.cell)} Å`;
  return summary.negative ? characteriseReason(summary.negative.reason) : 'Characterisation';
}

export function characteriseReason(reason: string): string {
  return CHARACTERISE_NEGATIVE[reason] ?? `Other (${reason})`;
}

export function edges(cell: Cell): string {
  return [cell.a, cell.b, cell.c].map((v) => fixed(v.value, 1)).join(' ');
}

export function angles(cell: Cell): string {
  return [cell.alpha, cell.beta, cell.gamma].map((v) => fixed(v.value, 1)).join(' ');
}

@Component({
  selector: 'r-characterise-view',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = summary();
    @if (s.negative; as n) {
      <p class="note" role="status"><b>{{ reason(n.reason) }}:</b> {{ n.message }}</p>
    }
    @if (s.angles_from === 'master') {
      <p class="note problem" role="status">
        The collection’s angles were not sent, so the master file’s were used, its two images read as a
        pair 90° apart. The master file writes a pair as if one image followed the other.
      </p>
    }
    @if (s.lattice; as l) {
      <p class="sub cell">
        {{ words(l.lattice.lattice) }} · a b c {{ edges(l.lattice.cell) }} Å · α β γ {{ angles(l.lattice.cell) }}°
      </p>
      <div class="kf" style="margin-top: 12px">
        <div><b>{{ l.lattice.lattice }}</b><span>lattice</span></div>
        <div><b>{{ pct(l.indexed_fraction) }}</b><span>indexed, image{{ l.from_images.length > 1 ? 's' : '' }} {{ l.from_images.join(', ') }}</span></div>
        @if (s.resolution_estimate; as r) {
          <div><b>{{ num(r.d, 1) }} Å</b><span>spots to</span></div>
        }
        <div><b>{{ totalSpots() }}</b><span>spots</span></div>
      </div>
    }

    <div class="g2">
      <section class="card" aria-label="Images">
        <h2>Images</h2>
        <div class="tb">
          <table class="t">
            <thead>
              <tr>
                <th scope="col" class="n">Image</th>
                <th scope="col" class="n">ω (°)</th>
                <th scope="col" class="n">Width (°)</th>
                <th scope="col" class="n">Spots</th>
                <th scope="col" class="n">Indexed</th>
              </tr>
            </thead>
            <tbody>
              @for (i of s.images ?? []; track i.image) {
                <tr>
                  <td class="n">{{ i.image }}</td>
                  <td class="n">{{ num(i.omega, 2) }}</td>
                  <td class="n">{{ num(i.width, 2) }}</td>
                  <td class="n">{{ n(i.spots) }}</td>
                  <td class="n">{{ i.indexed != null ? n(i.indexed) : '–' }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
        <p class="sub" style="margin: 8px 0 0">
          Angles {{ s.angles_from === 'signal' ? 'as the collection used them' : 'from the master file' }}.
          Each wedge is indexed on its own; the lattice is from the one that indexed the most spots.
        </p>
      </section>

      <div>
        @if (s.lattice; as l) {
          <section class="card" aria-label="Lattice">
            <h2>Lattice</h2>
            <dl class="kv">
              <dt>Cell in P1</dt>
              <dd>{{ edges(l.cell) }} Å, {{ angles(l.cell) }}°</dd>
              <dt>Highest symmetry</dt>
              <dd>{{ l.lattice.lattice }} <span class="sub">(distortion {{ num(l.lattice.distortion, 2) }}°)</span></dd>
              <dt>Space group</dt>
              <dd class="sub">not from a snapshot: it needs the intensities of a run</dd>
            </dl>
            @if (l.alternatives?.length) {
              <div class="tb" style="margin-top: 10px">
                <table class="t" aria-label="Other lattices the cell fits">
                  <thead>
                    <tr>
                      <th scope="col">Also fits</th>
                      <th scope="col">Cell (Å, °)</th>
                      <th scope="col" class="n">Distortion (°)</th>
                    </tr>
                  </thead>
                  <tbody>
                    @for (a of l.alternatives ?? []; track a.lattice) {
                      <tr>
                        <th scope="row">{{ a.lattice }}</th>
                        <td class="mono">{{ cellText(a) }}</td>
                        <td class="n">{{ num(a.distortion, 2) }}</td>
                      </tr>
                    }
                  </tbody>
                </table>
              </div>
            }
          </section>
        }
        <section class="card" aria-label="Strategy">
          <h2>Strategy</h2>
          <p class="sub">Strategy: not yet available for snapshots.</p>
        </section>
      </div>
    </div>
  `,
})
export class CharacteriseView {
  readonly summary = input.required<Characterise1>();

  protected readonly totalSpots = computed(() =>
    count((this.summary().images ?? []).reduce((sum, i) => sum + (i.spots ?? 0), 0)),
  );

  protected readonly reason = characteriseReason;
  protected readonly words = latticeWords;
  protected readonly edges = edges;
  protected readonly angles = angles;
  protected readonly num = fixed;
  protected readonly n = count;

  /** One decimal, so 99.8% is not shown as 100%. */
  protected pct(f: number): string {
    return `${fixed(f * 100, 1)}%`;
  }

  protected cellText(a: LatticeChoice): string {
    return `${edges(a.cell)}, ${angles(a.cell)}`;
  }
}
