import { ChangeDetectionStrategy, Component, inject, input } from '@angular/core';
import { Router } from '@angular/router';

/** A search of a list, kept in the page's address. */
@Component({
  selector: 'r-search',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <form role="search" (submit)="$event.preventDefault(); go(words.value, too.checked)">
      <input #words class="in" type="search" maxlength="200" [attr.aria-label]="what()" [placeholder]="what()" [value]="search() ?? ''" (search)="go(words.value, too.checked)" />
      <button class="btn">Search</button>
      <label><input #too type="checkbox" [checked]="!!retired()" (change)="go(words.value, too.checked)" /> with those retired</label>
    </form>
  `,
  styles: `
    form { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; margin-top: 12px; font-size: 13px; }
    .in { flex: 0 1 300px; }
  `,
})
export class Search {
  readonly address = input.required<string>();
  readonly what = input.required<string>();
  readonly search = input<string | undefined>();
  readonly retired = input<string | undefined>();
  private readonly router = inject(Router);

  protected go(words: string, retired: boolean): void {
    const queryParams = { search: words.trim() || null, retired: retired ? 'yes' : null };
    void this.router.navigate([this.address()], { queryParams });
  }
}
