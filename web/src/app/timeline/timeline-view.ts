import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  input,
  output,
  untracked,
  viewChild,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { Collection, Crystal, Timeline } from '../api/client';
import { count } from '../format';
import { chain, findings, imagesOf } from '../ui/rows';
import { StateChip } from '../ui/state-chip';
import { CrystalPicture } from './crystal-picture';
import { PictureDialog } from './picture-dialog';
import {
  calledOf,
  colourOf,
  hourMinute,
  noDataOf,
  picturesOf,
  placeOf,
  stoodAt,
  stops,
  titleOf,
  typeOf,
} from './timeline-data';
import { VisitStrip } from './visit-strip';

/** How many more crystals each asking shows. */
export const MORE = 15;

/**
 * A session's crystals, newest first, each with what was collected from it in the order
 * it was, a row each across the page, and the pictures taken before (web design, 5.3).
 */
@Component({
  selector: 'r-timeline',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, StateChip, CrystalPicture, PictureDialog, VisitStrip],
  template: `
    @if (timeline().crystals.length) {
      <section class="card" aria-label="The visit">
        <div class="hd"><h2>The visit</h2><span class="sub">{{ said() }}</span></div>
        <r-visit-strip [crystals]="timeline().crystals" (chosen)="goTo($event)" />
      </section>
      <div class="line">
        @for (s of rows(); track s.id) {
          @switch (s.kind) {
            @case ('day') { <h2 class="day">{{ s.text }}</h2> }
            @case ('gap') { <div class="rail gap" aria-hidden="true"></div><p class="pause">{{ s.text }}</p> }
            @case ('crystal') {
              <div class="rail at" [class.now]="s.now" aria-hidden="true">{{ s.from }}</div>
              <section class="card crystal" [attr.aria-labelledby]="'c-' + s.id">
                <div class="hd">
                  <div><h3 [id]="'c-' + s.id" tabindex="-1">{{ s.title }}</h3> <span class="sub">{{ s.place }}</span></div>
                  <span class="sub">{{ s.span }}</span>
                </div>
                <ol>
                  @for (c of s.collections; track c.id) {
                    <li [style.--type]="c.colour">
                      @if (c.picture; as p) {
                        <button type="button" class="pic" [attr.aria-label]="c.says" (click)="dialog().open(p.picture_id)">
                          <r-crystal-picture [picture]="p" />
                        </button>
                      } @else {
                        <span class="none">no picture</span>
                      }
                      <div class="what">
                        <div class="nm">
                          @if (c.datasetId) { <a [routerLink]="['/datasets', c.datasetId]">{{ c.called }}</a> } @else { {{ c.called }} }
                        </div>
                        <div class="type"><span class="mark" aria-hidden="true"></span>{{ c.type }}</div>
                        @if (c.state) { <div><r-state [state]="c.state" /></div> }
                      </div>
                      <div class="facts sub">
                        @for (f of c.facts; track $index) { <span>{{ f }}</span> }
                      </div>
                      <div class="res">
                        @if (c.chain.length) {
                          <div class="chain">
                            @for (l of c.chain; track l.pipeline) {
                              @if (l.resultId) {
                                <a [routerLink]="['/results', l.resultId]"><r-state [state]="l.state" [label]="l.label" /></a>
                              } @else {
                                <r-state [state]="l.state" [label]="l.label" />
                              }
                              @if (l.others) { <span class="sub" title="other runs of {{ l.pipeline }}">+{{ l.others }}</span> }
                            }
                          </div>
                        }
                        @for (f of c.findings; track $index) { <div class="found" [title]="f">{{ f }}</div> }
                        @if (c.none) { <div class="sub">{{ c.none }}</div> }
                      </div>
                    </li>
                  }
                </ol>
              </section>
            }
          }
        }
      </div>
      @if (left(); as n) {
        <p><button type="button" class="btn" (click)="more.emit(shown() + step)">Show earlier crystals ({{ n }} more)</button></p>
      }
      <r-picture-dialog [pictures]="pictures()" />
    } @else {
      <section class="card"><p class="sub">Nothing collected yet.</p></section>
    }
  `,
  styles: `
    /* Types of collection, for the strip too. Checked, in light and dark: 3:1 on a card,
       told apart by the colour-blind, and none near a state's colour. */
    :host { --t-run: #3c1599; --t-multipoint: #814869; --t-scan4d: #a670f3; --t-snapshot: #318ea2; --t-raster: #b18d2a; }
    @media (prefers-color-scheme: dark) {
      :host { --t-run: #6e5bdd; --t-multipoint: #c63170; --t-scan4d: #d9c6fe; --t-snapshot: #39aab6; --t-raster: #f0cf4c; }
    }
    .hd h2 { margin: 0; }
    .line { display: grid; grid-template-columns: 64px minmax(0, 1fr); margin-top: 6px; }
    .day { grid-column: 1 / -1; position: sticky; top: 0; z-index: 2; background: var(--bg); margin: 0; padding: 12px 0 6px; }
    .rail { border-right: 2px solid var(--line); }
    .at { position: relative; padding: 21px 14px 0 0; text-align: right; color: var(--mute); font-size: 13px; font-variant-numeric: tabular-nums; }
    .at::after { content: ''; position: absolute; right: -6px; top: 26px; width: 10px; height: 10px; box-sizing: border-box; border-radius: 50%; background: var(--panel); border: 2px solid var(--link); }
    .at.now::after { background: var(--run); }
    .gap { border-right-style: dashed; }
    .pause { margin: 0; padding: 8px 14px; color: var(--mute); font-size: 13px; }
    .crystal { margin: 6px 0 6px 14px; scroll-margin-top: 48px; }
    h3 { display: inline; margin: 0; font-size: 15px; color: var(--ink); text-transform: none; letter-spacing: 0; margin-right: 8px; overflow-wrap: anywhere; }
    ol { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 8px; }
    li {
      display: grid; grid-template: 'pic what facts res' / 150px minmax(0, 5fr) minmax(84px, 2fr) minmax(0, 8fr); gap: 4px 18px; align-items: start;
      padding: 8px 12px 8px 8px; border-left: 4px solid var(--type); border-radius: 4px 6px 6px 4px; background: color-mix(in srgb, var(--type) 6%, var(--panel)); font-size: 13px;
    }
    .pic, .none { grid-area: pic; border-radius: 6px; }
    .pic { all: unset; grid-area: pic; border-radius: 6px; cursor: zoom-in; }
    .pic:focus-visible { outline: 3px solid var(--link); outline-offset: 2px; }
    .none { display: grid; place-items: center; min-height: 64px; border: 1px dashed var(--line); color: var(--mute); font-size: 12px; }
    .what, .res { min-width: 0; display: grid; gap: 4px; justify-items: start; }
    .what { grid-area: what; }
    .res { grid-area: res; }
    .facts { grid-area: facts; display: grid; gap: 2px; font-variant-numeric: tabular-nums; }
    .nm { font-weight: 600; overflow-wrap: anywhere; }
    .type { display: flex; align-items: center; gap: 6px; }
    .mark { flex: none; width: 9px; height: 9px; border-radius: 2px; background: var(--type); }
    .chain { display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: center; --chip-wrap: normal; }
    .chain a:hover { text-decoration: none; filter: brightness(1.15); }
    .found { overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
    @media (max-width: 900px) {
      li { grid-template: 'pic what' 'pic facts' 'pic res' 1fr / 150px minmax(0, 1fr); }
      .facts { display: block; }
      .facts span + span::before { content: ' · '; }
    }
    @media (max-width: 640px) {
      .line { grid-template-columns: 46px minmax(0, 1fr); }
      .at { padding-right: 9px; font-size: 12px; }
      .crystal { margin-left: 10px; }
      li { grid-template: 'pic what' 'pic facts' 1fr 'res res' / 112px minmax(0, 1fr); column-gap: 10px; }
    }
  `,
})
export class TimelineView {
  readonly timeline = input.required<Timeline>();
  /** Asks for this many crystals with their collections. */
  readonly more = output<number>();

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly injector = inject(Injector);
  protected readonly dialog = viewChild.required(PictureDialog);
  protected readonly step = MORE;
  /** A crystal to go to once its collections have been read. */
  private wanted: string | null = null;

  protected readonly shown = computed(
    () => this.timeline().crystals.filter((c) => c.collections).length,
  );
  protected readonly left = computed(() => this.timeline().crystals.length - this.shown());
  protected readonly pictures = computed(() => picturesOf(this.timeline().crystals));
  protected readonly said = computed(() => {
    const crystals = this.timeline().crystals;
    const n = crystals.reduce((sum, c) => sum + c.count, 0);
    const some = (k: number, what: string) => `${count(k)} ${what}${k === 1 ? '' : 's'}`;
    return `${some(crystals.length, 'crystal')} · ${some(n, 'collection')}`;
  });
  protected readonly rows = computed(() => {
    const now = Date.now();
    return stops(this.timeline().crystals).map((s) =>
      s.kind === 'crystal' ? { ...s, ...this.crystal(s.crystal, now) } : s,
    );
  });

  constructor() {
    effect(() => {
      this.timeline();
      untracked(() => this.arrive());
    });
  }

  private crystal(c: Crystal, now: number) {
    const [from, to] = [hourMinute(c.start), hourMinute(c.end)];
    const collections = (c.collections ?? []).map((one) => this.collection(one, titleOf(c), now));
    return {
      from,
      title: titleOf(c),
      place: placeOf(c),
      span: from === to ? from : `${from} – ${to}`,
      now: collections.some((one) => one.state === 'collecting'),
      collections,
    };
  }

  private collection(c: Collection, title: string, now: number) {
    const dataset = c.processing?.dataset;
    const jobs = c.processing?.jobs ?? [];
    const picture = c.pictures.at(0) ?? null;
    const stood = picture ? stoodAt(picture) : '';
    const images = dataset ? imagesOf(dataset) : null;
    const called = calledOf(c);
    return {
      id: c.id,
      picture,
      called,
      says: `Enlarge the picture of ${title} before ${called}${stood ? `, at ${stood}` : ''}`,
      datasetId: dataset?.dataset_id ?? null,
      type: typeOf(c),
      colour: colourOf(c.type),
      facts: [
        hourMinute(c.at),
        picture?.omega != null ? `ω ${Number(picture.omega.toFixed(2))}°` : '',
        images ? `${count(images)} ${images === 1 ? 'image' : 'images'}` : '',
      ].filter(Boolean),
      state: dataset && dataset.state !== 'complete' ? dataset.state : null,
      chain: chain(jobs).map((l) => l.link),
      findings: findings(jobs),
      none: dataset ? null : noDataOf(c, now),
    };
  }

  /** To a crystal, asking for it first if it has not been read with its collections. */
  protected goTo(crystal: Crystal): void {
    this.wanted = crystal.id;
    const at = this.timeline().crystals.findIndex((c) => c.id === crystal.id);
    if (at >= this.shown()) this.more.emit(at + MORE);
    else this.arrive();
  }

  private arrive(): void {
    const id = this.wanted;
    if (!id || !this.timeline().crystals.find((c) => c.id === id)?.collections) return;
    this.wanted = null;
    afterNextRender(
      () => {
        const title = this.host.nativeElement.querySelector<HTMLElement>(`[id="c-${id}"]`);
        title?.focus({ preventScroll: true });
        title?.closest('section')?.scrollIntoView({ block: 'start' });
      },
      { injector: this.injector },
    );
  }
}
