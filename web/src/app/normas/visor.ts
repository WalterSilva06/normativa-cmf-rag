import { Component, computed, inject, input, numberAttribute, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api, Documento } from '../servicios/api';

@Component({
  selector: 'app-visor',
  imports: [RouterLink],
  templateUrl: './visor.html',
})
export default class Visor {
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

  constructor() {
    inject(Api)
      .listarDocumentos()
      .then(
        (documentos) => this.documentos.set(documentos),
        (error: Error) => this.error.set(error.message),
      );
  }
}
