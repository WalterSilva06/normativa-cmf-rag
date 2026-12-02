import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Fin } from '../servicios/api';
import { Historial } from '../servicios/historial';
import HistorialVista from './historial';

const FIN = {
  respuesta: [{ texto: 'Diez días.', citas: [1, 2] }],
  fuentes: [{ n: 1 }, { n: 2 }],
  sin_fuente: false,
  uso: { tokens_entrada: 10, tokens_salida: 5, costo_usd: 0.001 },
} as Fin;

describe('HistorialVista', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('rotula cada pregunta con «Consta · n fuentes» o «No consta»', async () => {
    TestBed.configureTestingModule({ providers: [provideRouter([])] });
    const historial = TestBed.inject(Historial);
    historial.agregar('¿Qué plazo hay?', FIN);
    historial.agregar('¿Y las tasas?', { ...FIN, fuentes: [], sin_fuente: true });
    const fixture = TestBed.createComponent(HistorialVista);
    await fixture.whenStable();
    const rotulos = [...(fixture.nativeElement as HTMLElement).querySelectorAll('.constancia')].map(
      (rotulo) => rotulo.textContent?.replace(/\s+/g, ' ').trim(),
    );
    expect(rotulos.sort()).toEqual(['Consta · 2 fuentes', 'No consta']);
  });
});
