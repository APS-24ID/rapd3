import { provideZonelessChangeDetection } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';

import { FakeHub, FakeStreams } from '../../testing/fakes';
import { asked, group, member, user } from '../../testing/fixtures';
import { HubError, type Me } from '../api/client';
import { routes } from '../app.routes';
import { HUB, OPEN_STREAM } from '../hub';
import { wanted } from './asked';

/** Someone's view: staff, or Ada, who is in the example group. */
const as = (staff: boolean, admin = false): Me => ({
  sign_in: false,
  view_as: true,
  sharing: false,
  person: {
    sub: staff ? 'u9' : 'u1',
    name: staff ? 'Stan Example' : 'Ada Example',
    email: null,
    staff,
    groups: staff ? [] : [{ group_id: 'g1', group_name: 'Example group', admin }],
  },
});

function filled(me: Me): FakeHub {
  const hub = new FakeHub();
  hub.meIs = me;
  hub.groupsAre = [group()];
  hub.usersAre = [user(), user({ user_id: 'u2', user_name: 'Bob Example', email: 'bob@example.org' })];
  const admin = !!me.person?.groups[0]?.admin;
  hub.membersAre = [
    member({ roles: admin ? ['admin', 'member'] : ['member'] }),
    member({ user_id: 'u2', user_name: 'Bob Example', email: 'bob@example.org', roles: ['pi', 'member'] }),
  ];
  return hub;
}

async function open(hub: FakeHub, url: string) {
  TestBed.configureTestingModule({
    providers: [
      provideZonelessChangeDetection(),
      provideRouter(routes, withComponentInputBinding()),
      { provide: HUB, useValue: hub },
      { provide: OPEN_STREAM, useValue: new FakeStreams().open },
    ],
  });
  const harness = await RouterTestingHarness.create(url);
  const settle = async () => {
    await new Promise((done) => setTimeout(done, 10));
    await harness.fixture.whenStable();
  };
  await settle();
  const page = () => harness.routeNativeElement as HTMLElement;
  const buttons = () => [...page().querySelectorAll('button')];
  const called = (b: HTMLButtonElement) => b.getAttribute('aria-label') ?? b.textContent?.trim();
  const press = async (name: string) => {
    const found = buttons().find((b) => called(b) === name);
    if (!found) throw new Error(`no button ${name}: ${buttons().map(called)}`);
    found.click();
    await settle();
  };
  const type = async (field: string, text: string) => {
    const box = page().querySelector<HTMLInputElement>(`[data-field="${field}"]`)!;
    box.value = text;
    box.dispatchEvent(new Event('input'));
    await settle();
  };
  const tick = async (selector: string) => {
    page().querySelector<HTMLInputElement>(selector)!.click();
    await settle();
  };
  const has = (name: string) => buttons().some((b) => called(b) === name);
  return { page, press, type, tick, has, text: () => page().textContent!.replace(/\s+/g, ' ') };
}

describe('a group’s page', () => {
  it('shows a member who else is in the group, with nothing to change', async () => {
    const { text, has, page } = await open(filled(as(false)), '/groups/g1');
    expect(text()).toContain('Bob Example');
    expect(text()).toContain('(you)');
    expect(has('Remove Bob Example')).toBe(false);
    expect(has('Edit')).toBe(false);
    expect(page().querySelector('form')).toBeNull();
  });

  it('lets its admin add someone, asking a name only for one rapd3 does not know', async () => {
    const hub = filled(as(false, true));
    const { page, press, type, text, tick } = await open(hub, '/groups/g1');
    expect(page().querySelector('[data-field="user_name"]')).toBeNull();
    expect(page().querySelector('[data-new="pi"]')).toBeNull(); // staff's to give
    hub.answers = [new HubError(404, 'rapd3 knows no one by this email')];
    await type('email', 'cy@example.org');
    await tick('[data-new="contact"]');
    await press('Add');
    expect(text()).toContain('give their name to add them as a new user');
    await type('user_name', 'Cy Example');
    await press('Add');
    expect(hub.did).toEqual([
      'add g1 cy@example.org - member+contact',
      'add g1 cy@example.org Cy Example member+contact',
    ]);
    expect(text()).toContain('Added Cy Example.');
    expect(page().querySelector<HTMLInputElement>('[data-field="email"]')!.value).toBe('');
  });

  it('lets its admin make another, and says why the hub refuses', async () => {
    const hub = filled(as(false, true));
    const { page, press, tick, text } = await open(hub, '/groups/g1');
    await press('Change the roles of Bob Example');
    expect(page().querySelector<HTMLInputElement>('[data-role="pi"]')!.disabled).toBe(true);
    await tick('[data-role="admin"]');
    await press('Save');
    expect(hub.did).toEqual(['roles g1 u2 member+pi+admin']);
    hub.answers = [new HubError(409, 'this is the group’s only admin')];
    await press('Remove Ada Example');
    expect(hub.did).toHaveLength(1); // asked first
    await press('Remove');
    expect(hub.did[1]).toBe('remove g1 u1');
    expect(text()).toContain('this is the group’s only admin');
    expect(text()).not.toContain('409');
  });

  it('gives its admin only the details that are theirs to correct', async () => {
    const hub = filled(as(false, true));
    const { page, press, type, has } = await open(hub, '/groups/g1');
    await press('Edit');
    const fields = [...page().querySelectorAll('r-details-form [data-field]')].map((f) => f.getAttribute('data-field'));
    expect(fields).toEqual(['institution', 'inst_short']);
    expect(has('Retire this group')).toBe(false);
    await type('institution', 'Example University');
    await press('Save');
    expect(hub.did).toEqual(['edit group g1 {"institution":"Example University"}']);
  });

  it('says what waits for the system the records live in, and what it refused', async () => {
    const hub = filled(as(false, true));
    hub.requestsAre = [
      asked(),
      asked({ change_id: 'c2', state: 'refused', action: 'change', reason: 'one PI only' }),
      asked({ change_id: 'c3', record: 'sample' }), // on the samples page
    ];
    const { press, text, has } = await open(hub, '/groups/g1');
    expect(text()).toContain('Waiting for Example home · 1 change');
    expect(text()).toContain('Example home refused to change what Bob Example is in the group: one PI only');
    expect(has('Withdraw all')).toBe(false);
    await press('Withdraw');
    await press('Dismiss');
    expect(hub.did).toEqual(['withdraw c1', 'dismiss c2']);
    hub.answers = [[asked()]];
    await press('Remove Bob Example');
    await press('Remove');
    expect(text()).not.toContain('is no longer in the group'); // it waits, and is listed
  });

  it('shows no people where the hub knows no one', async () => {
    const hub = filled({ sign_in: false, view_as: false, sharing: false, person: null });
    const { text } = await open(hub, '/groups/g1');
    expect(text()).toContain('People are shown only where rapd3 knows who asks');
    expect(hub.asked).not.toContain('members g1');
  });

  it('retires a group for staff, once they are sure', async () => {
    const hub = filled(as(true));
    const { press } = await open(hub, '/groups/g1');
    await press('Retire this group');
    expect(hub.did).toEqual([]);
    await press('Retire');
    expect(hub.did).toEqual(['retire group g1']);
  });
});

describe('the lists of groups and users', () => {
  it('shows a user their own groups, and which they look after', async () => {
    const { text, has, page } = await open(filled(as(false, true)), '/groups');
    expect(page().querySelector('h1')!.textContent).toBe('My groups');
    expect(text()).toContain('you are an admin');
    expect(has('New group')).toBe(false);
    expect(page().querySelector('r-search')).toBeNull();
  });

  it('makes a group for staff, and opens it', async () => {
    const hub = filled(as(true));
    hub.groupsAre.push(group({ group_id: 'new', group_name: 'New one' }));
    const { press, type } = await open(hub, '/groups');
    await press('New group');
    await type('group_name', 'New one');
    await press('Make the group');
    expect(hub.did).toEqual(['make group {"group_name":"New one"}']);
    expect(TestBed.inject(Router).url).toBe('/groups/new');
  });

  it('says that a group asked of another system will come', async () => {
    const hub = filled(as(true));
    hub.answers = [[asked({ record: 'group' })]];
    const { press, type, text } = await open(hub, '/groups');
    await press('New group');
    await type('group_name', 'New one');
    await press('Make the group');
    expect(text()).toContain('Asked of Example home. It shows here once Example home has done it.');
    expect(TestBed.inject(Router).url).toBe('/groups');
  });

  it('searches users from the address', async () => {
    const hub = filled(as(true));
    const { page, press } = await open(hub, '/users?search=bob');
    expect(hub.asked).toContain('users search=bob retired=false');
    page().querySelector<HTMLInputElement>('[type="search"]')!.value = 'ada';
    await press('Search');
    expect(TestBed.inject(Router).url).toBe('/users?search=ada');
    expect(hub.asked).toContain('users search=ada retired=false');
  });

  it('keeps users to staff', async () => {
    const hub = filled(as(false, true));
    const { text } = await open(hub, '/users/u2');
    expect(text()).toContain('For beamline staff');
    expect(hub.asked).not.toContain('user u2');
  });
});

describe('a user’s page', () => {
  it('sends only what staff changed, an emptied field as nothing', async () => {
    const hub = filled(as(true));
    hub.usersAre[1].short_name = 'bob';
    hub.inGroups = [{ group_id: 'g1', group_name: 'Example group', roles: ['admin', 'member'] }];
    const { press, type, tick, text } = await open(hub, '/users/u2');
    expect(text()).toContain('Example group Group admin');
    await press('Edit');
    await type('short_name', ' ');
    await tick('[data-field="staff"]');
    await press('Save');
    expect(hub.did).toEqual(['edit user u2 {"short_name":null,"staff":true}']);
  });

  it('does not offer staff to retire themselves', async () => {
    const hub = filled(as(true));
    hub.usersAre = [user({ user_id: 'u9', staff: true })];
    const { has } = await open(hub, '/users/u9');
    expect(has('Edit')).toBe(true);
    expect(has('Retire this user')).toBe(false);
  });
});

it('lets someone correct their own name', async () => {
  const hub = filled(as(false));
  hub.rows.set('', { data: { datasets: [], next: null }, seq: 1 });
  const { press, type } = await open(hub, '/me');
  await press('Change your name');
  await type('user_name', 'Ada B. Example');
  await press('Save');
  expect(hub.did).toEqual(['edit user u1 {"user_name":"Ada B. Example"}']);
});

it('says each change in words', () => {
  expect(wanted(asked())).toBe('add Bob Example to the group');
  expect(
    wanted(asked({ record: 'project', action: 'change', name: 'lyso', fields: ['spacegroup', 'min_res'] })),
  ).toBe('change the project lyso: spacegroup, min res');
});
