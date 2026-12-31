import type { Infrastructure, Machine } from '../api/client';
import type { IconName } from '../ui/icon';

/** One thing that runs, as a row of "what runs where". */
export interface Part {
  /** Its host name, or its address if it has no known name. */
  machine: string;
  /** Its address, unless that is all it is known by. */
  address: string;
  system: string;
  /** Whether the machine is named on this row: only on its first. */
  first: boolean;
  part: string;
  icon: IconName;
  state: string;
  label: string;
  does: string;
  since: string | null;
  version: string;
}

const NAMES: Record<string, { part: string; does: string }> = {
  sender: { part: 'Sender', does: 'tells the hub of new collections' },
  outlet: { part: 'Outlet', does: 'gives results to systems outside rapd3' },
};

const LABELS: Record<string, string> = {
  up: 'running',
  silent: 'stopped?',
  unknown: 'not heard from',
  'in use': 'in use',
  down: 'not reached',
};

/** The icon of a service, by the name it reports. */
export function serviceIcon(name: string): IconName {
  return name === 'sender' || name === 'outlet' ? name : 'service';
}

/** The icon of a server that a service relies on. */
function serverIcon(part: string): IconName {
  return part === 'Redis' ? 'messages' : /mongo|database/i.test(part) ? 'database' : 'service';
}

/** Everything that runs, by machine: the hub's own first, then the others by name. */
export function parts(i: Infrastructure): Part[] {
  const rows: Omit<Part, 'first'>[] = [];
  const known = new Map(i.machines.flatMap((m) => m.known_as.map((ref) => [ref, m])));
  const add = (machine: string | null, icon: IconName, part: string, state: string, does: string, more: Partial<Part> = {}) =>
    rows.push({
      ...place(machine ? known.get(machine) : undefined, machine),
      part,
      icon,
      state,
      label: LABELS[state] ?? state,
      does,
      since: null,
      version: '',
      ...more,
    });
  add(i.hub.host, 'hub', 'Hub', 'up', 'keeps the records and the queue, and serves these pages', {
    since: i.hub.started,
    version: `rapd3 ${i.hub.version}`,
  });
  for (const w of i.workers) {
    // The hub's own worker runs in the hub's process.
    const host = w.host ?? (w.name === 'local' ? i.hub.host : null);
    const doing = w.job ? `${w.job.pipeline}${w.job.step ? `, after ${w.job.step}` : ''}` : 'processes data';
    add(host, 'workers', `Worker ${w.name}`, w.state, doing, { since: w.ready_at });
  }
  for (const s of i.services) {
    const said = NAMES[s.name] ?? { part: s.name, does: '' };
    add(s.host, serviceIcon(s.name), said.part, s.state, s.message ? `${said.does}: ${s.message}` : said.does, {
      since: s.state === 'up' || s.state === 'warning' ? s.started : null,
      version: s.version ? `rapd3 ${s.version}` : '',
    });
  }
  const database = i.database.version ? `MongoDB ${i.database.version}` : 'MongoDB';
  for (const m of i.database.members) {
    const does = m.role === 'primary' ? 'holds the records; takes the writes' : 'holds a copy of the records';
    add(machineOf(m.address), 'database', 'Database', m.role, m.role === 'not reached' ? 'holds a copy of the records' : does, {
      version: database,
    });
  }
  const messages = i.messages.version ? `Redis ${i.messages.version}` : i.messages.kind;
  for (const host of i.messages.hosts.length ? i.messages.hosts : [i.hub.host]) {
    add(host, 'messages', i.messages.hosts.length ? 'Redis' : 'Messages', i.messages.state, 'carries messages between the hub and its workers', {
      version: messages,
    });
  }
  // The servers the services rely on, each once, unless the hub uses them too.
  const users = new Map<string, { host: string; part: string; by: string[]; ok: boolean }>();
  for (const s of i.services) {
    for (const u of s.uses) {
      for (const host of u.hosts.filter((h) => !i.messages.hosts.includes(h))) {
        const key = `${u.part} ${host}`;
        const row = users.get(key) ?? { host, part: u.part, by: [], ok: true };
        row.by.push(NAMES[s.name]?.part.toLowerCase() ?? s.name);
        row.ok &&= s.state === 'up';
        users.set(key, row);
      }
    }
  }
  for (const u of users.values()) {
    add(u.host, serverIcon(u.part), u.part, u.ok ? 'in use' : 'unknown', `used by the ${u.by.join(' and the ')}`);
  }

  const first = place(i.machines[0], i.hub.host).machine;
  const order = (m: string) => (m === first ? '' : m === 'unknown machine' ? '￿' : m);
  rows.sort((a, b) => order(a.machine).localeCompare(order(b.machine), undefined, { numeric: true }));
  return rows.map((r, n) => ({ ...r, first: n === 0 || rows[n - 1].machine !== r.machine }));
}

/** How a machine is shown; `ref` is what the answer calls it, if it is not in the list. */
function place(m: Machine | undefined, ref: string | null): Pick<Part, 'machine' | 'address' | 'system'> {
  const machine = m?.name ?? m?.address ?? ref ?? 'unknown machine';
  return { machine, address: m?.address && m.address !== machine ? m.address : '', system: m?.system ?? '' };
}

/** An address without its port. */
function machineOf(address: string): string {
  return address.replace(/:\d+$/, '');
}

/** What needs someone's attention, in a line each. */
export function problems(i: Infrastructure): string[] {
  const found: string[] = [];
  if (i.database.state !== 'up') found.push(`Database: ${i.database.message ?? i.database.state}`);
  if (i.messages.state !== 'up') found.push(`Messages: ${i.messages.message ?? i.messages.state}`);
  for (const s of i.services) {
    if (s.state === 'warning' || s.state === 'silent') {
      found.push(`${NAMES[s.name]?.part ?? s.name}: ${s.message ?? s.state}`);
    }
  }
  for (const w of i.workers) {
    if (w.state === 'offline') found.push(`Worker ${w.name} is offline`);
    for (const [pipeline, why] of Object.entries(w.cannot)) {
      found.push(`Worker ${w.name} cannot run ${pipeline}: ${why}`);
    }
  }
  if (!i.workers.some((w) => w.state !== 'offline')) found.push('No worker is running, so no job will');
  const disk = i.hub.disk;
  if (disk && disk.free / disk.total < 0.05) found.push('The hub’s disk is nearly full');
  return found;
}
