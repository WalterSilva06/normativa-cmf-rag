import { Component, inject, signal } from '@angular/core';
import { IsActiveMatchOptions, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { Api } from './servicios/api';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  template: `
    <header class="cabecera">
      <div class="membrete">
        <div>
          <h1>Normativa CMF</h1>
          <p>
            Preguntas sobre normas de la Comisión para el Mercado Financiero, con la norma y la
            página de cada afirmación.
          </p>
        </div>
        @if (normas() !== null) {
          <p class="conteo">
            {{ normas() }} {{ normas() === 1 ? 'norma cargada' : 'normas cargadas' }}
          </p>
        }
      </div>
      <nav class="navegacion" aria-label="Secciones">
        <a
          routerLink="/"
          routerLinkActive="activo"
          ariaCurrentWhenActive="page"
          [routerLinkActiveOptions]="soloInicio"
          >Preguntar</a
        >
        <a routerLink="/normas" routerLinkActive="activo" ariaCurrentWhenActive="page">Normas</a>
        <a routerLink="/historial" routerLinkActive="activo" ariaCurrentWhenActive="page"
          >Historial</a
        >
      </nav>
    </header>
    <main class="contenido"><router-outlet /></main>
    <footer class="aviso">
      Herramienta de consulta, no asesoría legal. Verifica la vigencia en cmfchile.cl.
    </footer>
  `,
})
export class App {
  // "/" queda activo también con ?h=… (una pregunta abierta desde el historial).
  protected readonly soloInicio: IsActiveMatchOptions = {
    paths: 'exact',
    queryParams: 'ignored',
    fragment: 'ignored',
    matrixParams: 'ignored',
  };
  protected readonly normas = signal<number | null>(null);

  constructor() {
    // Sin conteo si /documentos falla: cada vista muestra su propio error.
    inject(Api)
      .listarDocumentos()
      .then(
        (documentos) => this.normas.set(documentos.length),
        () => undefined,
      );
  }
}
