import { Component, DestroyRef, OnInit, computed, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api, Fin } from '../servicios/api';
import { Historial } from '../servicios/historial';

type Estado = 'vacio' | 'cargando' | 'escribiendo' | 'listo' | 'cancelado' | 'error';

// Preguntas de eval/preguntas.jsonl con norma: evaluar mide que su norma se recupere y se cite.
export const EJEMPLOS = [
  '¿Qué se entiende por un servicio inherente a una operación de crédito para efectos de los cobros?',
  '¿Puede abrir una cuenta corriente en un banco chileno una persona que no vive ni tiene domicilio en Chile?',
  '¿Qué ley le encargó a la CMF definir cómo se calcula el pago mínimo de las tarjetas de crédito?',
];
const SIN_FUENTE = 'No está en las normas cargadas. Prueba con otras palabras o revisa cmfchile.cl.';

@Component({
  selector: 'app-preguntar',
  imports: [RouterLink],
  templateUrl: './preguntar.html',
})
export default class Preguntar implements OnInit {
  private readonly api = inject(Api);
  private readonly historial = inject(Historial);
  private controlador?: AbortController;

  /** Id de una entrada del historial (`/?h=…`): se muestra sin volver a llamar a la API. */
  readonly h = input<string>();

  protected readonly ejemplos = EJEMPLOS;
  protected readonly sinFuente = SIN_FUENTE;
  protected readonly pregunta = signal('');
  protected readonly estado = signal<Estado>('vacio');
  protected readonly parcial = signal('');
  protected readonly fin = signal<Fin | null>(null);
  protected readonly error = signal('');
  /** Lo que lee el lector de pantalla: la respuesta al llegar el fin, no cada delta. */
  protected readonly anuncio = signal('');
  protected readonly elegida = signal<number | null>(null);
  protected readonly fuente = computed(
    () => this.fin()?.fuentes.find((fuente) => fuente.n === this.elegida()) ?? null,
  );
  protected readonly imagenFallida = signal<string | null>(null);
  protected readonly ocupado = computed(
    () => this.estado() === 'cargando' || this.estado() === 'escribiendo',
  );

  constructor() {
    // Salir de la vista corta la pregunta en curso: DeepSeek deja de generar tokens.
    inject(DestroyRef).onDestroy(() => this.controlador?.abort());
  }

  ngOnInit(): void {
    const id = this.h();
    const entrada = id ? this.historial.buscar(id) : undefined;
    if (entrada) {
      this.pregunta.set(entrada.pregunta);
      this.mostrar(entrada.fin);
    }
  }

  protected enviar(evento?: Event): void {
    evento?.preventDefault();
    if (this.ocupado()) {
      return;
    }
    const pregunta = this.pregunta().trim();
    if (pregunta.length < 3) {
      this.fallar('Escribe al menos 3 caracteres.');
      return;
    }
    void this.preguntar(pregunta);
  }

  protected usarEjemplo(ejemplo: string): void {
    this.pregunta.set(ejemplo);
    this.enviar();
  }

  protected alTeclear(evento: KeyboardEvent): void {
    if (evento.key === 'Enter' && !evento.shiftKey && !evento.isComposing) {
      this.enviar(evento);
    }
  }

  protected cancelar(): void {
    this.controlador?.abort();
  }

  private async preguntar(pregunta: string): Promise<void> {
    const controlador = (this.controlador = new AbortController());
    this.estado.set('cargando');
    this.parcial.set('');
    this.fin.set(null);
    this.elegida.set(null);
    this.anuncio.set('');
    try {
      for await (const evento of this.api.preguntar(pregunta, controlador.signal)) {
        if (evento.tipo === 'delta') {
          this.parcial.update((texto) => texto + evento.texto);
          this.estado.set('escribiendo');
        } else {
          this.historial.agregar(pregunta, evento.fin);
          this.mostrar(evento.fin);
        }
      }
    } catch (error) {
      if (controlador.signal.aborted) {
        this.estado.set('cancelado');
        this.anuncio.set('Pregunta cancelada.');
      } else {
        // TypeError: la red se cortó a mitad del stream. El texto parcial se descarta.
        this.fallar(
          error instanceof TypeError
            ? 'Se cortó la conexión con el servidor.'
            : (error as Error).message,
        );
      }
    }
  }

  private mostrar(fin: Fin): void {
    this.fin.set(fin);
    this.parcial.set('');
    this.estado.set('listo');
    this.anuncio.set(
      fin.sin_fuente ? SIN_FUENTE : fin.respuesta.map((bloque) => bloque.texto).join(''),
    );
  }

  private fallar(mensaje: string): void {
    this.error.set(mensaje);
    this.estado.set('error');
    this.anuncio.set(mensaje);
  }
}
