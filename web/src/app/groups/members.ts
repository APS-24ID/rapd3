import { ChangeDetectionStrategy, Component, computed, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { HubError, type Member, type Role } from '../api/client';
import { HUB, Session } from '../hub';
import { ROLES } from './fields';
import { Task, plainly } from './task';

/** Who is in a group; for its admins and staff, also adding, changing and removing them. */
@Component({
  selector: 'r-members',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink],
  template: `
    @if (task.error(); as e) { <p class="note problem" role="alert">{{ e }}</p> }
    @if (task.said(); as s) { <p class="note" role="status">{{ s }}</p> }
    <ul class="plain">
      @for (m of members(); track m.user_id) {
        <li [attr.data-user]="m.user_id">
          <div class="who">
            <span class="name">
              @if (staff()) { <a [routerLink]="['/users', m.user_id]">{{ m.user_name }}</a> } @else { {{ m.user_name }} }
              @if (m.user_id === me()) { <span class="sub">(you)</span> }
              @for (r of said(m); track r) { <span class="chip tag">{{ r }}</span> }
              @if (m.status === 'PROBATION') { <span class="chip warn" title="Staff have not yet made this person active">on probation</span> }
            </span>
            @if (m.email) { <a class="mail" [href]="'mailto:' + m.email">{{ m.email }}</a> }
          </div>
          @if (manages() && open()?.id !== m.user_id) {
            <span class="acts">
              <button type="button" class="btn small" [attr.aria-label]="'Change the roles of ' + m.user_name" (click)="show(m, 'roles')">Roles</button>
              <button type="button" class="btn small" [attr.aria-label]="'Remove ' + m.user_name" (click)="show(m, 'remove')">Remove</button>
            </span>
          }
          @if (open(); as o) {
            @if (o.id === m.user_id && manages()) {
              <div class="part">
                @if (o.what === 'roles') {
                  @for (r of roles; track r.role) {
                    <label class="role"><input type="checkbox" [attr.data-role]="r.role" [disabled]="r.role === 'pi' && !staff()" [checked]="chosen().includes(r.role)" (change)="toggle(r.role)" /> {{ r.label }} <small class="sub">{{ r.help }}</small></label>
                  }
                  <button type="button" class="btn main small" [disabled]="task.busy()" (click)="setRoles(m)">Save</button>
                } @else {
                  <span>Remove {{ m.user_name }} from the group? They will no longer see its work. What they did stays. </span>
                  <button type="button" class="btn main small" [disabled]="task.busy()" (click)="remove(m)">Remove</button>
                }
                <button type="button" class="btn small" [disabled]="task.busy()" (click)="open.set(null)">Cancel</button>
              </div>
            }
          }
        </li>
      } @empty { <li class="sub">No one yet.</li> }
    </ul>
    @if (manages() && !closed()) {
      <h3>Add someone</h3>
      <form (submit)="$event.preventDefault(); add()">
        <label>Email <input class="in" type="email" required maxlength="200" autocomplete="off" data-field="email" [value]="email()" (input)="email.set($any($event.target).value); unknown.set(null)" /></label>
        @if (unknown(); as u) {
          <p class="note" role="status">{{ u }}</p>
          <label>Name <input class="in" required maxlength="200" autocomplete="off" data-field="user_name" [value]="name()" (input)="name.set($any($event.target).value)" /></label>
        }
        <div>
          @for (r of roles; track r.role) {
            @if (r.role !== 'pi' || staff()) {
              <label class="role"><input type="checkbox" [attr.data-new]="r.role" [checked]="fresh().includes(r.role)" (change)="fresh.set(turned(fresh(), r.role))" /> {{ r.label }} <small class="sub">{{ r.help }}</small></label>
            }
          }
        </div>
        <button class="btn main" [disabled]="task.busy() || !email().trim() || (unknown() && !name().trim())">{{ task.busy() ? 'Adding…' : 'Add' }}</button>
      </form>
    }
  `,
  styles: `
    li { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; border-bottom: 1px solid var(--soft); padding: 8px 0 !important; }
    .who { flex: 1 1 260px; display: flex; flex-wrap: wrap; gap: 2px 14px; min-width: 0; }
    .name, .mail { overflow-wrap: anywhere; } .mail { font-size: 13px; }
    .acts { display: flex; gap: 6px; } .small { min-height: 30px; padding: 2px 10px; font-size: 12px; margin-right: 6px; }
    .part { flex-basis: 100%; margin: 4px 0; } .role { display: block; padding: 4px 0; }
    form label:not(.role) { display: block; font-size: 13px; margin-bottom: 8px; } form .in { display: block; width: min(100%, 340px); margin-top: 3px; }
    form .btn { margin-top: 8px; }
  `,
})
export class Members {
  readonly group = input.required<string>();
  readonly members = input.required<Member[]>();
  /** Whether whoever looks may change them. */
  readonly manages = input(false);
  /** A retired group takes no one new. */
  readonly closed = input(false);
  /** Something was changed or asked for. */
  readonly changed = output<void>();

  private readonly hub = inject(HUB);
  private readonly session = inject(Session);
  protected readonly staff = this.session.staff;
  protected readonly me = computed(() => this.session.person()?.sub);
  protected readonly task = new Task(true);
  protected readonly roles = ROLES;
  protected readonly open = signal<{ id: string; what: 'roles' | 'remove' } | null>(null);
  protected readonly chosen = signal<Role[]>([]);
  protected readonly email = signal('');
  protected readonly name = signal('');
  protected readonly fresh = signal<Role[]>([]);
  /** Why a name is needed as well: rapd3 knows no one by the email. */
  protected readonly unknown = signal<string | null>(null);

  protected said(m: Member): string[] {
    return ROLES.filter((r) => m.roles.includes(r.role)).map((r) => r.label.toLowerCase().replace('pi', 'PI'));
  }

  protected show(m: Member, what: 'roles' | 'remove'): void {
    this.chosen.set(m.roles);
    this.task.error.set(null);
    this.open.set({ id: m.user_id, what });
  }

  protected turned(roles: Role[], role: Role): Role[] {
    return roles.includes(role) ? roles.filter((r) => r !== role) : [...roles, role];
  }

  protected toggle(role: Role): void {
    this.chosen.set(this.turned(this.chosen(), role));
  }

  protected async setRoles(m: Member): Promise<void> {
    const roles: Role[] = ['member', ...this.chosen().filter((r) => r !== 'member')];
    await this.end(`Saved what ${m.user_name} is in the group.`, () =>
      this.hub.setRoles(this.group(), m.user_id, roles),
    );
  }

  protected async remove(m: Member): Promise<void> {
    await this.end(`${m.user_name} is no longer in the group.`, () =>
      this.hub.removeMember(this.group(), m.user_id),
    );
  }

  private async end(said: string, what: Parameters<Task['run']>[1]): Promise<void> {
    if (!(await this.task.run(said, what))) return;
    this.open.set(null);
    this.changed.emit();
  }

  protected async add(): Promise<void> {
    const email = this.email().trim();
    const user_name = this.unknown() ? this.name().trim() : null;
    const roles: Role[] = ['member', ...this.fresh()];
    let new_ = null as string | null;
    const done = await this.task.run(`Added ${user_name ?? email}.`, async () => {
      try {
        return await this.hub.addMember(this.group(), { email, user_name, roles });
      } catch (e) {
        if (!(e instanceof HubError && e.status === 404) || user_name) throw e;
        new_ = plainly(e);
        return [];
      }
    });
    if (new_) {
      this.task.said.set(null);
      this.unknown.set('rapd3 knows no one by this email. Check it, or give their name to add them as a new user.');
      return;
    }
    if (!done) return;
    this.email.set('');
    this.name.set('');
    this.fresh.set([]);
    this.unknown.set(null);
    this.changed.emit();
  }
}
