import { ChangeDetectionStrategy, Component } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

import { LiveMarkView } from './ui/live-mark';

@Component({
  selector: 'r-root',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterOutlet, RouterLink, RouterLinkActive, LiveMarkView],
  template: `
    <header class="top">
      <a class="brand" routerLink="/">rapd3</a>
      <nav>
        <a routerLink="/" routerLinkActive="on" [routerLinkActiveOptions]="{ exact: true }">Datasets</a>
      </nav>
      <div class="right"><r-live-mark /></div>
    </header>
    <router-outlet />
  `,
  styles: `
    .top { background: var(--top); color: #fff; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 18px; padding: 8px 20px; }
    .brand { font-weight: 700; font-size: 16px; color: #fff; letter-spacing: 0.2px; }
    nav { display: flex; gap: 2px; flex-wrap: wrap; }
    nav a { color: #d3dce6; padding: 10px; border-radius: 6px; }
    nav a.on { background: #2b4366; color: #fff; }
    nav a:hover { color: #fff; text-decoration: none; }
    .right { margin-left: auto; color: #d3dce6; font-size: 13px; }
    @media (max-width: 640px) { .top { padding: 6px 12px; } }
  `,
})
export class App {}
