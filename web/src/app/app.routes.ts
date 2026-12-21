import type { Routes } from '@angular/router';

/** Page addresses are a public interface and are kept stable (web design, section 4). */
export const routes: Routes = [
  {
    path: '',
    title: 'rapd3 · datasets',
    loadComponent: () => import('./datasets/datasets-page').then((m) => m.DatasetsPage),
  },
  {
    path: 'datasets/:id',
    title: 'rapd3 · dataset',
    loadComponent: () => import('./dataset/dataset-page').then((m) => m.DatasetPage),
  },
  {
    path: '**',
    title: 'rapd3',
    loadComponent: () => import('./not-yet').then((m) => m.NotYet),
  },
];
