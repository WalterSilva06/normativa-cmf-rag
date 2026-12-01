import { Routes } from '@angular/router';

export const routes: Routes = [
  {
    path: '',
    title: 'Normativa CMF · preguntas con fuente citada',
    loadComponent: () => import('./preguntar/preguntar'),
  },
  {
    path: 'normas',
    title: 'Normas cargadas · Normativa CMF',
    loadComponent: () => import('./normas/normas'),
  },
  {
    path: 'normas/:id/:pagina',
    title: 'Página de la norma · Normativa CMF',
    loadComponent: () => import('./normas/visor'),
  },
  {
    path: 'historial',
    title: 'Historial · Normativa CMF',
    loadComponent: () => import('./historial/historial'),
  },
  { path: '**', redirectTo: '' },
];
