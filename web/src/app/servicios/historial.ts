import { Injectable, signal } from '@angular/core';
import type { Fin } from './api';

/** Una pregunta guardada con su evento `fin` completo. */
export interface Entrada {
  id: string;
  pregunta: string;
  fecha: string;
  fin: Fin;
}

export const CLAVE_HISTORIAL = 'normativa-cmf.historial';
export const MAXIMO_HISTORIAL = 20;

/** Las últimas preguntas con su respuesta, solo en este navegador: no se reenvían a la API. */
@Injectable({ providedIn: 'root' })
export class Historial {
  private readonly lista = signal<Entrada[]>(leer());
  readonly entradas = this.lista.asReadonly();

  agregar(pregunta: string, fin: Fin): Entrada {
    const entrada: Entrada = {
      id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
      pregunta,
      fecha: new Date().toISOString(),
      fin,
    };
    this.guardar([entrada, ...this.lista()].slice(0, MAXIMO_HISTORIAL));
    return entrada;
  }

  buscar(id: string): Entrada | undefined {
    return this.lista().find((entrada) => entrada.id === id);
  }

  borrar(): void {
    this.guardar([]);
  }

  private guardar(entradas: Entrada[]): void {
    this.lista.set(entradas);
    try {
      localStorage.setItem(CLAVE_HISTORIAL, JSON.stringify(entradas));
    } catch {
      // Sin espacio o con el almacenamiento bloqueado, el historial vive solo en esta pestaña.
    }
  }
}

function leer(): Entrada[] {
  try {
    const guardado = JSON.parse(localStorage.getItem(CLAVE_HISTORIAL) ?? '[]');
    return Array.isArray(guardado) ? guardado : [];
  } catch {
    return [];
  }
}
