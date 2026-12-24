import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  untracked,
} from '@angular/core';
import { Location } from '@angular/common';
import { toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map } from 'rxjs';

import { signInUrl } from './api/client';
import { LiveMark, Session } from './hub';
import { LiveMarkView } from './ui/live-mark';

@Component({
  selector: 'r-root',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterOutlet, RouterLink, RouterLinkActive, LiveMarkView],
  template: `
    @if (shared) {
      <header class="top"><span class="brand">rapd3</span><span class="right">shared result</span></header>
      <router-outlet />
    } @else {
    <header class="top">
      <a class="brand" routerLink="/">rapd3</a>
      @if (state().kind !== 'unknown') {
      <nav>
        @if (staff()) {
          <a routerLink="/" routerLinkActive="on" [routerLinkActiveOptions]="{ exact: true }">Status</a>
        } @else {
          <a routerLink="/me" routerLinkActive="on">My work</a>
        }
        <a routerLink="/datasets" routerLinkActive="on">Datasets</a>
        <a routerLink="/sessions" routerLinkActive="on">Sessions</a>
        <a routerLink="/projects" routerLinkActive="on">Projects</a>
        <a routerLink="/samples" routerLinkActive="on">Samples</a>
        <a routerLink="/groups" routerLinkActive="on">Groups</a>
        @if (staff() && name()) { <a routerLink="/users" routerLinkActive="on">Users</a> }
        @if (staff()) {
          <a routerLink="/jobs" routerLinkActive="on">Jobs</a>
          <a routerLink="/infrastructure" routerLinkActive="on">Infrastructure</a>
        }
      </nav>
      }
      <div class="right">
        <r-live-mark />
        @switch (state().kind) {
          @case ('signed-in') {
            <span class="who">{{ name() }}</span>
            <button type="button" class="out" (click)="signOut()">Sign out</button>
          }
          @case ('viewing') {
            <span class="as" title="For development: this address shows rapd3 as this person sees it">
              {{ staff() ? 'staff' : 'user' }} view · {{ name() }}
            </span>
          }
          @case ('signed-out') {
            <a class="in" [href]="signInHref()">Sign in</a>
          }
        }
      </div>
    </header>
    @switch (state().kind) {
      @case ('signed-out') {
        <main class="sign-in">
          <h1>Sign in to rapd3</h1>
          <p>This rapd3 shows its datasets and results to the people it lets in.</p>
          <a class="button" [href]="signInHref()">Sign in</a>
        </main>
      }
      @case ('unknown') {}
      @default {
        <router-outlet />
      }
    }
    }
  `,
  styles: `
    .top { background: var(--top); color: #fff; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 18px; padding: 8px 20px; }
    .brand { font-weight: 700; font-size: 16px; color: #fff; letter-spacing: 0.2px; }
    nav { display: flex; gap: 2px; flex-wrap: wrap; }
    nav a { color: #d3dce6; padding: 10px; border-radius: 6px; }
    nav a.on { background: #2b4366; color: #fff; }
    nav a:hover { color: #fff; text-decoration: none; }
    .right { margin-left: auto; color: #d3dce6; font-size: 13px; display: flex; align-items: center; gap: 14px; }
    .who { color: #fff; }
    .as { color: #14243b; background: #ffd479; border-radius: 6px; padding: 4px 10px; font-weight: 600; }
    .out, .in { color: #d3dce6; background: none; border: 1px solid #4a6285; border-radius: 6px; padding: 6px 10px; font: inherit; cursor: pointer; }
    .out:hover, .in:hover { color: #fff; border-color: #fff; text-decoration: none; }
    .sign-in { max-width: 420px; margin: 72px auto; padding: 0 20px; text-align: center; }
    .sign-in h1 { font-size: 22px; margin-bottom: 8px; }
    .sign-in p { color: var(--mute); margin-bottom: 20px; }
    .button { display: inline-block; background: var(--run); color: var(--panel); border-radius: 6px; padding: 10px 20px; font-weight: 600; }
    .button:hover { text-decoration: none; filter: brightness(1.1); }
    @media (max-width: 640px) { .top { padding: 6px 12px; } }
  `,
})
export class App {
  private readonly session = inject(Session);
  private readonly router = inject(Router);
  private readonly mark = inject(LiveMark);
  /** Opened by a share link, by someone with no account: no session is asked for. */
  protected readonly shared = inject(Location).path().startsWith('/shared/');
  protected readonly state = this.session.state;
  /** To come back to the page the visitor asked for. */
  protected readonly signInHref = toSignal(
    this.router.events.pipe(
      filter((e) => e instanceof NavigationEnd),
      map(() => signInUrl(this.router.url)),
    ),
    { initialValue: signInUrl(this.router.url) },
  );
  protected readonly name = computed(() => this.session.person()?.name ?? '');
  protected readonly staff = this.session.staff;

  constructor() {
    if (this.shared) return;
    void this.session.check();
    // A stream that drops may mean the session has ended: ask the hub.
    effect(() => {
      const kind = this.mark.live()?.kind;
      if (kind === 'reconnecting' || kind === 'offline') {
        untracked(() => this.session.lost());
      }
    });
  }


  protected async signOut(): Promise<void> {
    await this.session.signOut();
  }
}
