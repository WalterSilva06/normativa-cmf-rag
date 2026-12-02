import { Injectable } from '@angular/core';

/** Una fuente citada en la respuesta, tal como la arma la API. */
export interface Fuente {
  n: number;
  documento_id: number;
  norma: string;
  titulo: string;
  pagina: number;
  texto_citado: string;
  url: string;
  imagen: string;
}

/** El evento `fin` de `POST /preguntar`: la respuesta armada con sus citas `[n]`. */
export interface Fin {
  respuesta: { texto: string; citas: number[] }[];
  fuentes: Fuente[];
  sin_fuente: boolean;
  uso: { tokens_entrada: number; tokens_salida: number; costo_usd: number };
}

/** Una norma cargada, de `GET /documentos`. */
export interface Documento {
  id: number;
  tipo: string;
  numero: number;
  anio: number;
  titulo: string;
  url: string;
  paginas: number;
}

export type EventoPregunta = { tipo: 'delta'; texto: string } | { tipo: 'fin'; fin: Fin };

@Injectable({ providedIn: 'root' })
export class Api {
  private documentos?: Promise<Documento[]>;

  /**
   * Pregunta a `POST /preguntar` y entrega cada delta de texto y el fin a medida que llegan.
   * Lanza un Error con un texto para mostrar; abortar `senal` lanza el AbortError de fetch.
   * Lee el SSE con fetch y no con EventSource, que solo hace GET y se reconecta solo: repetiría
   * una pregunta que cuesta tokens.
   */
  async *preguntar(pregunta: string, senal: AbortSignal): AsyncGenerator<EventoPregunta> {
    const respuesta = await pedir('/preguntar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pregunta }),
      signal: senal,
    });
    if (!respuesta.body) {
      throw new Error('El servidor respondió sin contenido.');
    }
    for await (const { evento, datos } of leerSse(respuesta.body)) {
      if (evento === 'delta') {
        yield { tipo: 'delta', texto: JSON.parse(datos).texto };
      } else if (evento === 'fin') {
        yield { tipo: 'fin', fin: JSON.parse(datos) };
        return;
      } else if (evento === 'error') {
        throw new Error(JSON.parse(datos).mensaje);
      }
    }
    throw new Error('La conexión se cortó antes de terminar la respuesta.');
  }

  /** Las normas cargadas. Se piden una vez; un error deja pedirlas de nuevo. */
  listarDocumentos(): Promise<Documento[]> {
    this.documentos ??= pedir('/documentos')
      .then((respuesta) => respuesta.json())
      .catch((error) => {
        this.documentos = undefined;
        throw error;
      });
    return this.documentos;
  }
}

/** Lee un cuerpo `text/event-stream` y entrega cada evento entero, aunque llegue partido. */
export async function* leerSse(
  cuerpo: ReadableStream<Uint8Array>,
): AsyncGenerator<{ evento: string; datos: string }> {
  const lector = cuerpo.getReader();
  const decodificador = new TextDecoder();
  let pendiente = '';
  let crPrevio = false;
  try {
    for (;;) {
      const { value, done } = await lector.read();
      if (done) {
        return;
      }
      let trozo = decodificador.decode(value, { stream: true });
      // Un \r\n puede quedar partido entre dos chunks: no cuenta como dos saltos de línea.
      if (crPrevio && trozo.startsWith('\n')) {
        trozo = trozo.slice(1);
      }
      crPrevio = trozo.endsWith('\r');
      pendiente += trozo.replace(/\r\n?/g, '\n');
      let corte;
      while ((corte = pendiente.indexOf('\n\n')) !== -1) {
        const evento = parsearEvento(pendiente.slice(0, corte));
        pendiente = pendiente.slice(corte + 2);
        if (evento) {
          yield evento;
        }
      }
    }
  } finally {
    // Si el consumidor deja de leer antes del final, se suelta la conexión.
    lector.cancel().catch(() => undefined);
  }
}

function parsearEvento(bloque: string): { evento: string; datos: string } | null {
  let evento = 'message';
  const datos: string[] = [];
  for (const linea of bloque.split('\n')) {
    const dosPuntos = linea.indexOf(':');
    if (dosPuntos === 0) {
      continue; // comentario, como los ping que mantienen viva la conexión
    }
    const campo = dosPuntos === -1 ? linea : linea.slice(0, dosPuntos);
    const valor = dosPuntos === -1 ? '' : linea.slice(dosPuntos + 1).replace(/^ /, '');
    if (campo === 'event') {
      evento = valor;
    } else if (campo === 'data') {
      datos.push(valor);
    }
  }
  return datos.length ? { evento, datos: datos.join('\n') } : null;
}

async function pedir(url: string, opciones?: RequestInit): Promise<Response> {
  let respuesta: Response;
  try {
    respuesta = await fetch(url, opciones);
  } catch (error) {
    // fetch lanza TypeError ante una falla de red; el AbortError de cancelar pasa tal cual.
    throw error instanceof TypeError ? new Error('No se pudo conectar con el servidor.') : error;
  }
  if (!respuesta.ok) {
    const datos = await respuesta.json().catch(() => ({}));
    throw new Error(
      respuesta.status === 422
        ? 'La pregunta debe tener entre 3 y 500 caracteres.'
        : typeof datos.detail === 'string'
          ? datos.detail
          : // 502 lo da el proxy de ng serve cuando no alcanza la API: servir no corre.
            respuesta.status === 502
            ? 'No se pudo conectar con el servidor.'
            : `El servidor respondió con el error ${respuesta.status}.`,
    );
  }
  return respuesta;
}
