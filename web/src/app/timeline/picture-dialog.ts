import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  input,
  signal,
  viewChild,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { fullDate } from '../format';
import { CrystalPicture } from './crystal-picture';
import { type Shown, stoodAt } from './timeline-data';

/** A larger view of a picture, and from it the ones taken before and after. */
@Component({
  selector: 'r-picture-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, CrystalPicture],
  template: `
    <dialog #box aria-label="Picture of a crystal" (close)="id.set(null)" (click)="outside($event)" (keydown)="key($event)">
      @if (now(); as s) {
        <div class="hd">
          <div aria-live="polite">
            <b>{{ s.title }}</b> before
            @if (s.datasetId; as d) { <a [routerLink]="['/datasets', d]" (click)="box.close()">{{ s.called }}</a> } @else { {{ s.called }} }
            <div class="sub">{{ when(s.picture.taken_at) }}{{ stood() ? ' · ' + stood() : '' }}</div>
          </div>
          <button type="button" class="btn" (click)="box.close()">Close</button>
        </div>
        @for (p of [s.picture]; track p.picture_id) {
          <r-crystal-picture class="pic" [picture]="p" [big]="true" [alt]="alt()" [style.--ratio]="p.width / p.height" />
        }
        <div class="pager">
          <button type="button" class="btn" [attr.aria-disabled]="at() === 0" (click)="step(-1)">Earlier</button>
          <button type="button" class="btn" [attr.aria-disabled]="at() === pictures().length - 1" (click)="step(1)">Later</button>
          <span class="sub">{{ at() + 1 }} of {{ pictures().length }}{{ s.picture.beam_px ? ' · the red mark is where the beam goes through' : '' }}</span>
        </div>
      }
    </dialog>
  `,
  styles: `
    dialog { border: 1px solid var(--line); border-radius: 10px; background: var(--panel); color: var(--ink); padding: 14px 16px; max-width: 96vw; }
    dialog::backdrop { background: #000a; }
    .hd { flex-wrap: nowrap; align-items: flex-start; margin-bottom: 10px; overflow-wrap: anywhere; }
    .pic { width: min(86vw, 960px, calc((100dvh - 190px) * var(--ratio))); }
    .pager { flex-wrap: wrap; }
    /* Not the disabled attribute, which would take the focus, and with it the arrow keys */
    [aria-disabled='true'] { opacity: 0.45; cursor: default; }
  `,
})
export class PictureDialog {
  /** Every picture that may be shown, in the order they were taken. */
  readonly pictures = input.required<Shown[]>();

  private readonly box = viewChild.required<ElementRef<HTMLDialogElement>>('box');
  /** Kept by id: pictures that arrive meanwhile move none out of view. */
  protected readonly id = signal<string | null>(null);
  protected readonly at = computed(() =>
    this.pictures().findIndex((s) => s.picture.picture_id === this.id()),
  );
  protected readonly now = computed(() => this.pictures()[this.at()] ?? null);
  protected readonly stood = computed(() => {
    const s = this.now();
    return s ? stoodAt(s.picture) : '';
  });
  protected readonly alt = computed(() => {
    const s = this.now();
    return s ? `${s.title} before ${s.called}${this.stood() ? `, at ${this.stood()}` : ''}` : '';
  });
  protected readonly when = fullDate;

  open(pictureId: string): void {
    this.id.set(pictureId);
    this.box().nativeElement.showModal();
  }

  protected step(by: number): void {
    const next = this.pictures()[this.at() + by];
    if (next) this.id.set(next.picture.picture_id);
  }

  protected key(e: KeyboardEvent): void {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!by) return;
    e.preventDefault();
    this.step(by);
  }

  /** A click on the dark around the box closes it. */
  protected outside(e: MouseEvent): void {
    const box = this.box().nativeElement;
    if (e.target !== box) return;
    const r = box.getBoundingClientRect();
    const within = e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
    if (!within) box.close();
  }
}
