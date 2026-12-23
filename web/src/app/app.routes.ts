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
