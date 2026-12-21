import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

/** An address the site does not show (yet). */
@Component({
  selector: 'r-not-yet',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    <main>
      <h1>Not here yet</h1>
      <p class="sub">This site has no page at <span class="mono">{{ address }}</span> yet.</p>
      <p><a routerLink="/">Recent datasets</a></p>
    </main>
  `,
})
export class NotYet {
  protected readonly address = inject(Router).url;
}
