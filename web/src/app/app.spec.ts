import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { App } from './app';
import { Api, Documento } from './servicios/api';

describe('App', () => {
  it('muestra en la cabecera cuántas normas hay cargadas', async () => {
    const documentos = [{ id: 7 }, { id: 9 }] as Documento[];
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: Api, useValue: { listarDocumentos: async () => documentos } },
      ],
    });
    const elemento: HTMLElement = TestBed.createComponent(App).nativeElement;
    await vi.waitFor(() =>
      expect(elemento.querySelector('.conteo')?.textContent?.trim()).toBe('2 normas cargadas'),
    );
  });
});
