import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Api, Documento } from '../servicios/api';
import Normas from './normas';
import Visor from './visor';

const DOCUMENTOS: Documento[] = [
  { id: 7, tipo: 'NCG', numero: 580, anio: 2026, titulo: 'Atención de clientes', url: 'https://x/ncg.pdf', paginas: 3 },
  { id: 9, tipo: 'CIR', numero: 2000, anio: 2025, titulo: 'Reclamos', url: 'https://x/cir.pdf', paginas: 1 },
];

function configurar() {
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      { provide: Api, useValue: { listarDocumentos: async () => DOCUMENTOS } },
    ],
  });
}

describe('Normas', () => {
  it('filtra por tipo y por número o título sin tildes', async () => {
    configurar();
    const fixture = TestBed.createComponent(Normas);
    const elemento: HTMLElement = fixture.nativeElement;
    const normas = () => [...elemento.querySelectorAll('.lista .norma')].map((a) => a.textContent?.trim());
    await vi.waitFor(() => expect(normas()).toEqual(['NCG 580/2026', 'CIR 2000/2025']));

    const campo = elemento.querySelector('input')!;
    campo.value = 'atencion';
    campo.dispatchEvent(new Event('input'));
    await vi.waitFor(() => expect(normas()).toEqual(['NCG 580/2026']));

    campo.value = '';
    campo.dispatchEvent(new Event('input'));
    const selector = elemento.querySelector('select')!;
    selector.value = 'CIR';
    selector.dispatchEvent(new Event('change'));
    await vi.waitFor(() => expect(normas()).toEqual(['CIR 2000/2025']));
  });
});

describe('Visor', () => {
  async function montar(id: string, pagina: string) {
    configurar();
    const fixture = TestBed.createComponent(Visor);
    fixture.componentRef.setInput('id', id);
    fixture.componentRef.setInput('pagina', pagina);
    const elemento: HTMLElement = fixture.nativeElement;
    await vi.waitFor(() => expect(elemento.querySelector('h2')).not.toBeNull());
    return elemento;
  }

  it('muestra la página con anterior, siguiente y el PDF en esa página', async () => {
    const elemento = await montar('7', '2');
    expect(elemento.querySelector('img')?.getAttribute('src')).toBe('/paginas/7/2.png');
    const enlaces = [...elemento.querySelectorAll('.paginacion a')].map((a) => a.getAttribute('href'));
    expect(enlaces).toEqual(['/normas/7/1', '/normas/7/3', 'https://x/ncg.pdf#page=2']);
  });

  it('avisa una página fuera de la norma y una norma que no existe', async () => {
    expect((await montar('7', '4')).textContent).toContain('no hay una página 4');
    TestBed.resetTestingModule();
    expect((await montar('99', '1')).textContent).toContain('No hay una norma cargada con ese id.');
  });
});
