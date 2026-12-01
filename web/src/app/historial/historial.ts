import { Component, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Historial, MAXIMO_HISTORIAL } from '../servicios/historial';

@Component({
  selector: 'app-historial',
  imports: [RouterLink],
  templateUrl: './historial.html',
})
export default class HistorialVista {
  private readonly historial = inject(Historial);
  protected readonly entradas = this.historial.entradas;
  protected readonly maximo = MAXIMO_HISTORIAL;

  protected fecha(iso: string): string {
    return new Date(iso).toLocaleString('es-CL', { dateStyle: 'short', timeStyle: 'short' });
  }

  protected borrar(): void {
    if (confirm(`¿Borrar las ${this.entradas().length} preguntas guardadas?`)) {
      this.historial.borrar();
    }
  }
}
