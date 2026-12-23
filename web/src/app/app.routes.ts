import { inject } from '@angular/core';
import type { CanMatchFn, Routes } from '@angular/router';

import { Session } from './hub';

/** For staff; anyone else goes on to the next route that fits the address. */
const staff: CanMatchFn = async () => {
  const session = inject(Session);
  await session.known();
  return session.staff();
};
/** Once the hub has said whose pages these are. */
const known: CanMatchFn = () => inject(Session).known().then(() => true);
const forStaff = () => import('./for-staff').then((m) => m.ForStaff);

/** Page addresses are a public interface and are kept stable (web design, section 4). */
export const routes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    title: 'rapd3 · status',
    canMatch: [staff],
    loadComponent: () => import('./status/status-page').then((m) => m.StatusPage),
  },
  {
    path: '',
    pathMatch: 'full',
    title: 'rapd3 · my work',
    data: { start: true },
    loadComponent: () => import('./people/me-page').then((m) => m.MePage),
  },
  {
    path: 'me',
    title: 'rapd3 · my work',
    canMatch: [known],
    loadComponent: () => import('./people/me-page').then((m) => m.MePage),
  },
  { path: 'beamlines', redirectTo: '' },
  {
    path: 'jobs',
    title: 'rapd3 · jobs',
    canMatch: [staff],
    loadComponent: () => import('./jobs/jobs-page').then((m) => m.JobsPage),
  },
  { path: 'jobs', title: 'rapd3', loadComponent: forStaff },
  {
    path: 'datasets',
    title: 'rapd3 · datasets',
    loadComponent: () => import('./datasets/datasets-page').then((m) => m.DatasetsPage),
  },
  {
    path: 'datasets/:id',
    title: 'rapd3 · dataset',
    loadComponent: () => import('./dataset/dataset-page').then((m) => m.DatasetPage),
  },
  {
    path: 'results/:id',
    title: 'rapd3 · result',
    loadComponent: () => import('./result/result-page').then((m) => m.ResultPage),
  },
  {
    path: 'sessions',
    title: 'rapd3 · sessions',
    loadComponent: () => import('./people/sessions-page').then((m) => m.SessionsPage),
  },
  {
    path: 'sessions/:id',
    title: 'rapd3 · session',
    loadComponent: () => import('./people/session-page').then((m) => m.SessionPage),
  },
  {
    path: 'projects',
    title: 'rapd3 · projects',
    loadComponent: () => import('./people/projects-page').then((m) => m.ProjectsPage),
  },
  {
    path: 'projects/:id',
    title: 'rapd3 · project',
    loadComponent: () => import('./people/project-page').then((m) => m.ProjectPage),
  },
  {
    path: 'infrastructure',
    title: 'rapd3 · infrastructure',
    canMatch: [staff],
    loadComponent: () =>
      import('./infrastructure/infrastructure-page').then((m) => m.InfrastructurePage),
  },
  { path: 'infrastructure', title: 'rapd3', loadComponent: forStaff },
  {
    path: '**',
    title: 'rapd3',
    loadComponent: () => import('./not-yet').then((m) => m.NotYet),
  },
];
