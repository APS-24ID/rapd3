import { ChangeDetectionStrategy, Component, ElementRef, computed, inject, input, signal, viewChild } from '@angular/core';

import type { FileRef, NewShare, Share } from '../api/client';
import { fullDate } from '../format';
import { plainly } from '../groups/task';
import { HUB } from '../hub';

type Mode = NewShare['mode'];
type Days = NonNullable<NewShare['days']>;

/** The roles a download link gives, as the hub's `SHARED_ROLES` has them. */
const PROCESSED = ['merged', 'unmerged', 'model', 'map_coefficients'];

/** Making a link to a result for someone with no account, and ending those made. */
@Component({
  selector: 'r-share-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <dialog #box aria-labelledby="share-title" (close)="made.set(null)">
      <div class="hd">
        <h2 id="share-title">Share this result</h2>
        <button type="button" class="btn small" (click)="box.close()">Close</button>
      </div>
      <p class="sub first">Whoever has the link can open this one result, without an account. They see nothing else in rapd3.</p>
      @if (error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }

      @if (made(); as link) {
        <div class="part" role="status">
          <p>Your link</p>
          <div class="copy">
            <input #address class="in mono" readonly aria-label="The link" [value]="link" (focus)="address.select()" />
            <button type="button" class="btn main" (click)="copy(address)">{{ copied() ? 'Copied' : 'Copy' }}</button>
          </div>
          <p class="plain">Copy it now: rapd3 keeps no copy and cannot show it again.</p>
          <button type="button" class="btn small" (click)="made.set(null)">Make another</button>
        </div>
      } @else {
        <form (submit)="$event.preventDefault(); make()">
          <fieldset>
            <legend>They can</legend>
            <label><input type="radio" name="mode" value="view" [checked]="mode() === 'view'" (change)="mode.set('view')" /> View <span class="sub">the figures, tables and plots</span></label>
            <label [class.sub]="!downloads()"><input type="radio" name="mode" value="download" [disabled]="!downloads()" [checked]="mode() === 'download'" (change)="mode.set('download')" /> View and download
              <span class="sub">{{ downloads() ? 'also ' + downloads() : 'this result has no processed data' }}</span></label>
          </fieldset>
          @if (mode() === 'download') {
            <p class="note">Files go out exactly as they were made, with any names a program wrote inside them. Images, logs and reports are never included.</p>
          }
          <label class="days">The link works for
            <select class="in" (change)="days.set(+$any($event.target).value)">
              @for (d of choices; track d.days) { <option [value]="d.days" [selected]="d.days === days()">{{ d.label }}</option> }
            </select>
          </label>
          <button class="btn main" [disabled]="busy()">{{ busy() ? 'Making…' : 'Make a link' }}</button>
        </form>
      }

      <h3>Links to this result</h3>
      <ul class="plain">
        @for (s of live(); track s.share_id) {
          <li [attr.data-share]="s.share_id">
            <div class="what">
              <b>{{ s.mode === 'download' ? 'View and download' : 'View' }}</b>
              @if (s.state === 'stopped') { <span class="chip warn" title="Whoever made it may no longer see this result">stopped</span> }
              <div class="sub">Made by {{ s.made_by }}, {{ when(s.made) }} · until {{ when(s.expires) }}</div>
              <div class="sub">{{ use(s) }}</div>
            </div>
            @if (ending() === s.share_id) {
              <span class="acts">
                <button type="button" class="btn main small" [disabled]="busy()" (click)="end(s)">End it now</button>
                <button type="button" class="btn small" (click)="ending.set(null)">Keep</button>
              </span>
            } @else {
              <button type="button" class="btn small" [attr.aria-label]="'End the link made ' + when(s.made)" (click)="ending.set(s.share_id)">End</button>
            }
          </li>
        } @empty { <li class="sub">{{ links() ? 'None working.' : 'Reading…' }}</li> }
      </ul>
      @if (past().length) {
        <details>
          <summary>Ended or expired ({{ past().length }})</summary>
          <ul class="plain">
            @for (s of past(); track s.share_id) {
              <li class="sub">{{ s.mode === 'download' ? 'View and download' : 'View' }}, made by {{ s.made_by }} · {{ s.ended ? 'ended ' + when(s.ended) : 'expired ' + when(s.expires) }} · {{ use(s) }}</li>
            }
          </ul>
        </details>
      }
    </dialog>
  `,
  styles: `
    dialog { width: min(560px, calc(100vw - 20px)); max-height: calc(100dvh - 20px); overflow: auto; padding: 16px 18px; border: 1px solid var(--line); border-radius: 10px; background: var(--panel); color: var(--ink); }
    dialog::backdrop { background: rgb(0 0 0 / 45%); }
    h2 { margin: 0; } .first { margin: 6px 0 12px; }
    fieldset { border: 0; padding: 0; margin: 0; } legend { padding: 0; font-weight: 600; margin-bottom: 4px; }
    fieldset label { display: block; padding: 5px 0; } .days { display: block; margin: 12px 0; } .days .in { margin-left: 6px; }
    .copy { display: flex; gap: 8px; margin-bottom: 8px; } .copy .in { flex: 1; min-width: 0; }
    .part > p.plain { font-weight: 400; font-size: 13px; color: var(--ink); text-transform: none; }
    li { display: flex; gap: 10px; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--soft); padding: 8px 0 !important; }
    .what { min-width: 0; font-size: 13px; } .acts { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
    .small { min-height: 30px; padding: 2px 10px; font-size: 12px; }
    details { margin-top: 10px; font-size: 13px; } summary { cursor: pointer; color: var(--link); }
  `,
})
export class ShareDialog {
  readonly result = input.required<string>();
  readonly files = input<FileRef[]>([]);

  private readonly hub = inject(HUB);
  private readonly box = viewChild.required<ElementRef<HTMLDialogElement>>('box');
  protected readonly when = fullDate;
  protected readonly choices: { days: Days; label: string }[] = [
    { days: 7, label: '7 days' },
    { days: 30, label: '30 days' },
    { days: 90, label: '90 days' },
    { days: 365, label: '1 year' },
  ];
  protected readonly mode = signal<Mode>('view');
  protected readonly days = signal<number>(30);
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly made = signal<string | null>(null);
  protected readonly copied = signal(false);
  protected readonly ending = signal<string | null>(null);
  protected readonly links = signal<Share[] | null>(null);
  protected readonly live = computed(() => (this.links() ?? []).filter((s) => s.state === 'working' || s.state === 'stopped'));
  protected readonly past = computed(() => (this.links() ?? []).filter((s) => s.state === 'ended' || s.state === 'expired'));
  /** The files a download link would give, by name. */
  protected readonly downloads = computed(() =>
    this.files().filter((f) => PROCESSED.includes(f.role)).map((f) => f.name).join(', '),
  );

  show(): void {
    this.error.set(null);
    this.made.set(null);
    this.ending.set(null);
    this.mode.set('view');
    this.days.set(30);
    this.box().nativeElement.showModal();
    void this.doing(async () => {});
  }

  protected use(s: Share): string {
    if (!s.opened && !s.downloaded) return 'not opened yet';
    const times = (n: number) => (n === 1 ? 'once' : `${n.toLocaleString()} times`);
    const files = s.downloaded ? `, ${s.downloaded.toLocaleString()} ${s.downloaded === 1 ? 'file' : 'files'} downloaded` : '';
    return `opened ${times(s.opened)}${files}, last ${fullDate(s.last_used)}`;
  }

  protected make(): Promise<void> {
    return this.doing(async () => {
      const { link } = await this.hub.share(this.result(), { mode: this.mode(), days: this.days() as Days });
      this.copied.set(false);
      this.made.set(link);
    });
  }

  protected end(s: Share): Promise<void> {
    return this.doing(async () => {
      await this.hub.endShare(this.result(), s.share_id);
      this.ending.set(null);
    });
  }

  protected async copy(address: HTMLInputElement): Promise<void> {
    address.select();
    try {
      await navigator.clipboard.writeText(address.value);
      this.copied.set(true);
    } catch {
      this.error.set('The browser would not copy it. It is selected: copy it from there.');
    }
  }

  /** Does something, then reads the links as they now are. */
  private async doing(what: () => Promise<void>): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    this.error.set(null);
    try {
      await what();
      this.links.set(await this.hub.shares(this.result()));
    } catch (e) {
      this.error.set(plainly(e));
    } finally {
      this.busy.set(false);
    }
  }
}
