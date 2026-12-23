import type { Routes } from '@angular/router';

/** Page addresses are a public interface and are kept stable (web design, section 4). */
export const routes: Routes = [
  {
    path: '',
    title: 'rapd3 · status',
    loadComponent: () => import('./status/status-page').then((m) => m.StatusPage),
  },
  { path: 'beamlines', redirectTo: '' },
  {
    path: 'jobs',
    title: 'rapd3 · jobs',
    loadComponent: () => import('./jobs/jobs-page').then((m) => m.JobsPage),
  },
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
    loadComponent: () =>
      import('./infrastructure/infrastructure-page').then((m) => m.InfrastructurePage),
  },
  {
    path: '**',
    title: 'rapd3',
    loadComponent: () => import('./not-yet').then((m) => m.NotYet),
  },
];
