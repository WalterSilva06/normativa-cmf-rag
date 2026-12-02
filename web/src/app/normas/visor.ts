import { Component, computed, inject, input, numberAttribute, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Api, Documento } from '../servicios/api';

@Component({
  selector: 'app-visor',
  imports: [RouterLink],
  templateUrl: './visor.html',
  // Sin modificadores: Alt+← y los demás atajos quedan para el navegador.
  host: {
    '(document:keydown.arrowleft)': 'pasarPagina(-1)',
    '(document:keydown.arrowright)': 'pasarPagina(1)',
  },
})
export default class Visor {
  private readonly router = inject(Router);
  readonly id = input.required({ transform: numberAttribute });
  readonly pagina = input.required({ transform: numberAttribute });

  protected readonly documentos = signal<Documento[] | null>(null);
  protected readonly error = signal('');
  protected readonly documento = computed(() =>
    this.documentos()?.find((documento) => documento.id === this.id()),
  );
  protected readonly existe = computed(() => {
    const paginas = this.documento()?.paginas ?? 0;
    return Number.isInteger(this.pagina()) && this.pagina() >= 1 && this.pagina() <= paginas;
  });
  protected readonly imagen = computed(() => `/paginas/${this.id()}/${this.pagina()}.png`);
  protected readonly imagenFallida = signal<string | null>(null);
  /** La página siguiente, precargada para que pasar de página sea instantáneo. */
  protected readonly siguiente = computed(() =>
    this.existe() && this.pagina() < this.documento()!.paginas
      ? `/paginas/${this.id()}/${this.pagina() + 1}.png`
      : null,
  );

  constructor() {
    inject(Api)
      .listarDocumentos()
      .then(
        (documentos) => this.documentos.set(documentos),
        (error: Error) => this.error.set(error.message),
      );
  }

  protected pasarPagina(paso: number): void {
    const documento = this.documento();
    const destino = this.pagina() + paso;
    if (documento && this.existe() && destino >= 1 && destino <= documento.paginas) {
      void this.router.navigate(['/normas', documento.id, destino]);
    }
  }
}
