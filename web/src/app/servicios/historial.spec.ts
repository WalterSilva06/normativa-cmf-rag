import type { Fin } from './api';
import { CLAVE_HISTORIAL, Historial, MAXIMO_HISTORIAL } from './historial';

const FIN: Fin = {
  respuesta: [{ texto: 'Diez días.', citas: [1] }],
  fuentes: [],
  sin_fuente: false,
  uso: { tokens_entrada: 5000, tokens_salida: 800, costo_usd: 0.036 },
};

describe('Historial', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('guarda como máximo 20 preguntas, la más reciente primero', () => {
    const historial = new Historial();
    for (let i = 1; i <= 25; i++) {
      historial.agregar(`Pregunta ${i}`, FIN);
    }
    const preguntas = historial.entradas().map((entrada) => entrada.pregunta);
    expect(MAXIMO_HISTORIAL).toBe(20);
    expect(preguntas.length).toBe(20);
    expect(preguntas[0]).toBe('Pregunta 25');
    expect(preguntas.at(-1)).toBe('Pregunta 6');
    expect(new Set(historial.entradas().map((entrada) => entrada.id)).size).toBe(20);
  });

  it('persiste al recargar, con el fin completo', () => {
    const entrada = new Historial().agregar('¿Qué plazo hay?', FIN);
    const recargado = new Historial();
    expect(recargado.entradas()).toEqual([entrada]);
    expect(recargado.buscar(entrada.id)?.fin).toEqual(FIN);
  });

  it('borrar vacía la lista y lo guardado', () => {
    const historial = new Historial();
    historial.agregar('¿Qué plazo hay?', FIN);
    historial.borrar();
    expect(historial.entradas()).toEqual([]);
    expect(new Historial().entradas()).toEqual([]);
  });

  it('lo guardado ilegible empieza vacío', () => {
    localStorage.setItem(CLAVE_HISTORIAL, '{no es json');
    expect(new Historial().entradas()).toEqual([]);
  });
});
