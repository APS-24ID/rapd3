import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

/** An address the site does not show yet, such as `/results/{id}` before its page exists. */
@Component({
  selector: 'r-not-yet',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    <main>
      <h1>Not here yet</h1>
      <p class="sub">This site has no page at <span class="mono">{{ address }}</span> yet.</p>
      @if (result) {
        <p>The result's record is at <a [href]="'/api/v1/results/' + result">/api/v1/results/{{ result }}</a>.</p>
      }
      <p><a routerLink="/">Recent datasets</a></p>
    </main>
  `,
})
export class NotYet {
  protected readonly address = inject(Router).url;
  protected readonly result = /^\/results\/([^/?#]+)/.exec(this.address)?.[1];
}
