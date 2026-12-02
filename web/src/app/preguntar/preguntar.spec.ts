import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Api, EventoPregunta, Fin } from '../servicios/api';
import { Historial } from '../servicios/historial';
import Preguntar from './preguntar';

const FIN: Fin = {
  respuesta: [
    { texto: 'El plazo es de diez días', citas: [1] },
    { texto: '.', citas: [] },
  ],
  fuentes: [
    {
      n: 1,
      documento_id: 9,
      norma: 'CIR 2000/2025',
      titulo: 'Reclamos',
      pagina: 1,
      texto_citado: 'Plazo de diez días.',
      url: 'https://www.cmfchile.cl/normativa/cir_2000_2025.pdf#page=1',
      imagen: '/paginas/9/1.png',
    },
  ],
  sin_fuente: false,
  uso: { tokens_entrada: 5000, tokens_salida: 800, costo_usd: 0.036 },
};

function montar(preguntar: (pregunta: string, senal: AbortSignal) => AsyncGenerator<EventoPregunta>) {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Api, useValue: { preguntar } }],
  });
  const fixture = TestBed.createComponent(Preguntar);
  const elemento: HTMLElement = fixture.nativeElement;
  return { fixture, elemento };
}

describe('Preguntar', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('Cancelar aborta la pregunta en curso y descarta el texto parcial', async () => {
    let senal!: AbortSignal;
    const { fixture, elemento } = montar(async function* (_pregunta, s) {
      senal = s;
      yield { tipo: 'delta', texto: 'El plazo' };
      await new Promise((_, rechazar) => s.addEventListener('abort', () => rechazar(s.reason)));
    });
    await fixture.whenStable();
    elemento.querySelector<HTMLButtonElement>('.ejemplo')!.click();
    await vi.waitFor(() => expect(elemento.querySelector('.respuesta')?.textContent).toBe('El plazo'));

    elemento.querySelector<HTMLButtonElement>('.secundario')!.click();
    await vi.waitFor(() => expect(elemento.textContent).toContain('Pregunta cancelada.'));
    expect(senal.aborted).toBe(true);
    expect(elemento.querySelector('.respuesta')).toBeNull();
    expect(elemento.querySelector('.secundario')).toBeNull();
    expect(TestBed.inject(Historial).entradas()).toEqual([]);
  });

  it('el fin muestra las citas, abre su fuente y queda en el historial', async () => {
    const { fixture, elemento } = montar(async function* () {
      yield { tipo: 'delta', texto: 'El plazo es' };
      yield { tipo: 'fin', fin: FIN };
    });
    await fixture.whenStable();
    elemento.querySelector<HTMLButtonElement>('.ejemplo')!.click();
    await vi.waitFor(() => expect(elemento.querySelector('.cita')).not.toBeNull());
    expect(elemento.querySelector('.respuesta')?.textContent).toBe('El plazo es de diez días[1].');
    expect(elemento.querySelector('[aria-live="polite"]')?.textContent).toContain(
      'El plazo es de diez días.',
    );

    elemento.querySelector<HTMLButtonElement>('.cita')!.click();
    await vi.waitFor(() => expect(elemento.querySelector('mark')?.textContent).toBe('Plazo de diez días.'));
    expect(elemento.querySelector('.cita')?.getAttribute('aria-pressed')).toBe('true');
    expect(elemento.querySelector('.panel a[href="/normas/9/1"]')).not.toBeNull();
    const [entrada] = TestBed.inject(Historial).entradas();
    expect(entrada.fin).toEqual(FIN);
  });

  it('sin fuente muestra el rótulo «No consta» junto al aviso', async () => {
    const { fixture, elemento } = montar(async function* () {
      yield { tipo: 'fin', fin: { ...FIN, respuesta: [], fuentes: [], sin_fuente: true } };
    });
    await fixture.whenStable();
    elemento.querySelector<HTMLButtonElement>('.ejemplo')!.click();
    await vi.waitFor(() =>
      expect(elemento.querySelector('.constancia')?.textContent?.trim()).toBe('No consta'),
    );
    expect(elemento.querySelector('.sin-fuente')?.textContent).toContain(
      'No está en las normas cargadas.',
    );
    expect(elemento.querySelector('.respuesta')).toBeNull();
  });

  it('una entrada del historial se muestra sin llamar a la API', async () => {
    const preguntar = vi.fn();
    const { fixture, elemento } = montar(preguntar);
    const entrada = TestBed.inject(Historial).agregar('¿Qué plazo hay?', FIN);
    fixture.componentRef.setInput('h', entrada.id);
    await fixture.whenStable();
    expect(elemento.querySelector('textarea')?.value).toBe('¿Qué plazo hay?');
    expect(elemento.querySelector('.respuesta')?.textContent).toBe('El plazo es de diez días[1].');
    expect(preguntar).not.toHaveBeenCalled();
  });
});
