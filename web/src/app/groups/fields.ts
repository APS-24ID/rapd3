import type { Role } from '../api/client';
import type { Detail } from './details-form';

export const GROUP: Detail[] = [
  { field: 'group_name', label: 'Name', needed: true },
  { field: 'short_name', label: 'Short name' },
  { field: 'institution', label: 'Institution' },
  { field: 'inst_short', label: 'Institution’s short name' },
  { field: 'status', label: 'Status', choices: ['ACTIVE', 'INACTIVE'] },
];
/** What a group's admin may correct of it. */
export const GROUP_ADMINS = GROUP.filter((d) => ['institution', 'inst_short'].includes(d.field));

export const USER: Detail[] = [
  { field: 'user_name', label: 'Name', needed: true },
  { field: 'short_name', label: 'Short name' },
  { field: 'email', label: 'Email', help: 'they sign in with it', needed: true },
  { field: 'status', label: 'Status', choices: ['ACTIVE', 'PROBATION'] },
  { field: 'staff', label: 'Beamline staff', help: 'sees and changes everything', check: true },
];
/** What everyone may correct of themselves. */
export const OWN = USER.filter((d) => ['user_name', 'short_name'].includes(d.field));

/** What a member may also be. */
export const ROLES: { role: Role; label: string; help: string }[] = [
  { role: 'admin', label: 'Group admin', help: 'looks after the group’s members' },
  { role: 'contact', label: 'Contact', help: 'whom the beamline writes to' },
  { role: 'pi', label: 'PI', help: 'set by beamline staff' },
];
