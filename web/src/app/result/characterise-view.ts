import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { count, fixed } from '../format';
import {
  CHARACTERISE_NEGATIVE,
  type Characterise1,
  type CollectionPlan,
  LIMITS,
  type LatticeChoice,
  latticeName,
} from './characterise1';
import type { Cell } from './reduce1';

/**
 * The `characterise/1` view (ADR 0018): what a snapshot shows of a crystal. Read
 * from the summary alone, so any characterise pipeline shows the same figures.
 */

/** The page's heading: the lattice and how far the spots reach, "Primitive tetragonal · about 2.0 Å". */
export function characteriseTitle(summary: Characterise1): string {
  const l = summary.lattice?.lattice;
  const d = summary.resolution_estimate?.d;
  if (l) return `${latticeName(l.lattice)}${d != null ? ` · about ${fixed(d, 1)} Å` : ''}`;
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
        a b c {{ edges(l.lattice.cell) }} Å · α β γ {{ angles(l.lattice.cell) }}°
      </p>
      <div class="kf" style="margin-top: 12px">
        <div><b>{{ totalSpots() }}</b><span>spots</span></div>
        <div><b>{{ pct(l.indexed_fraction) }}</b><span>indexed, image{{ l.from_images.length > 1 ? 's' : '' }} {{ l.from_images.join(', ') }}</span></div>
        @if (s.resolution_estimate; as r) {
          <div><b>{{ num(r.d, 1) }} Å</b><span>spots to</span></div>
        }
        <div><b>{{ num(l.lattice.distortion, 2) }}°</b><span>bent to fit the lattice</span></div>
      </div>
    }

    <ng-content />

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
              <dd>{{ name(l.lattice.lattice) }} ({{ l.lattice.lattice }}) <span class="sub">(distortion {{ num(l.lattice.distortion, 2) }}°)</span></dd>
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
                        <th scope="row">{{ name(a.lattice) }} <span class="sub">({{ a.lattice }})</span></th>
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
          @if (s.strategy; as t) {
            @if (t.assumed_limits?.length) {
              <p class="note problem" role="status">
                Not a plan to collect by yet: some of this beamline’s limits have not been confirmed, and
                these are guesses: {{ limits(t.assumed_limits) }}.
              </p>
            }
            <div class="tb" style="margin-top: 10px">
              <table class="t" aria-label="Planned collections">
                <thead>
                  <tr>
                    <th scope="col"></th>
                    <th scope="col" class="n">Native</th>
                    <th scope="col" class="n">Anomalous</th>
                  </tr>
                </thead>
                <tbody>
                  @for (row of planRows; track row.label) {
                    <tr>
                      <th scope="row">{{ row.label }}</th>
                      <td class="n">{{ row.of(t.native) }}</td>
                      <td class="n">{{ row.of(t.anomalous) }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
            <p class="sub" style="margin: 8px 0 0">
              Planned for point group {{ t.point_group }} from
              image{{ t.from_images.length > 1 ? 's' : '' }} {{ t.from_images.join(', ') }}, integrated by
              DIALS in {{ t.lattice }}. The resolution is a prediction, where CC½ falls to 0.3.
            </p>
            @if (planNotes().length) {
              <ul class="sub" aria-label="Notes on the strategy" style="margin: 8px 0 0; padding-left: 18px">
                @for (note of planNotes(); track note) {
                  <li>{{ note }}</li>
                }
              </ul>
            }
          } @else {
            <p class="sub">{{ s.strategy_missing || 'No strategy was planned from this snapshot.' }}</p>
          }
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

  protected readonly planRows: { label: string; of: (p: CollectionPlan) => string }[] = [
    { label: 'Start (°)', of: (p) => fixed(p.start, 1) },
    { label: 'Range (°)', of: (p) => fixed(p.range, 1) },
    { label: 'Image width (°)', of: (p) => fixed(p.oscillation, 2) },
    { label: 'Images', of: (p) => count(p.images) },
    { label: 'Exposure (s)', of: (p) => fixed(p.exposure, 4) },
    { label: 'Transmission (%)', of: (p) => fixed(p.transmission, 2) },
    { label: 'Distance (mm)', of: (p) => fixed(p.distance, 0) },
    { label: 'Resolution (Å)', of: (p) => (p.d_cc_half == null ? '–' : fixed(p.d_cc_half, 2)) },
    { label: 'Completeness (%)', of: (p) => (p.completeness == null ? '–' : fixed(p.completeness, 1)) },
    {
      label: 'Anomalous pairs (%)',
      of: (p) => (p.anom_completeness == null ? '–' : fixed(p.anom_completeness, 1)),
    },
    { label: 'Multiplicity', of: (p) => (p.multiplicity == null ? '–' : fixed(p.multiplicity, 1)) },
  ];

  protected readonly planNotes = computed(() => {
    const t = this.summary().strategy;
    if (!t) return [];
    return [...new Set([...(t.notes ?? []), ...(t.native.notes ?? []), ...(t.anomalous.notes ?? [])])];
  });

  protected limits(names: string[] | undefined): string {
    return (names ?? []).map((n) => LIMITS[n] ?? n).join(', ');
  }

  protected readonly reason = characteriseReason;
  protected readonly name = latticeName;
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
