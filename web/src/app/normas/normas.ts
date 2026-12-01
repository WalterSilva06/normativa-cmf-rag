import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api, Documento } from '../servicios/api';

@Component({
  selector: 'app-normas',
  imports: [RouterLink],
  templateUrl: './normas.html',
})
export default class Normas {
  protected readonly tipos = ['NCG', 'CIR', 'OFC'];
  protected readonly tipo = signal('');
  protected readonly texto = signal('');
  protected readonly documentos = signal<Documento[] | null>(null);
  protected readonly error = signal('');
  protected readonly filtradas = computed(() => {
    const texto = normalizar(this.texto().trim());
    return (this.documentos() ?? []).filter(
      (documento) =>
        (!this.tipo() || documento.tipo === this.tipo()) &&
        normalizar(`${documento.tipo} ${documento.numero}/${documento.anio} ${documento.titulo}`).includes(
          texto,
        ),
    );
  });

  constructor() {
    inject(Api)
      .listarDocumentos()
      .then(
        (documentos) => this.documentos.set(documentos),
        (error: Error) => this.error.set(error.message),
      );
  }
}

/** Minúsculas y sin tildes: "atencion" encuentra "Atención". */
function normalizar(texto: string): string {
  return texto.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
}
