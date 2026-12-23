import { ChangeDetectionStrategy, Component } from '@angular/core';
import { RouterLink } from '@angular/router';

/** What a group's member finds at an address of the staff's pages. */
@Component({
  selector: 'r-for-staff',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    <main>
      <h1>For beamline staff</h1>
      <p class="sub">This page shows every group’s work, so only staff can open it.</p>
      <p><a routerLink="/me">My sessions and projects</a></p>
    </main>
  `,
})
export class ForStaff {}
