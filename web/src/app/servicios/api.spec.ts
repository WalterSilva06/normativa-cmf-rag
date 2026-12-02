import { TestBed } from '@angular/core/testing';
import { Api, Fin, leerSse } from './api';

const codificador = new TextEncoder();

function cuerpo(...chunks: (string | Uint8Array)[]): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controlador) {
      for (const chunk of chunks) {
        controlador.enqueue(typeof chunk === 'string' ? codificador.encode(chunk) : chunk);
      }
      controlador.close();
    },
  });
}

async function juntar<T>(eventos: AsyncIterable<T>): Promise<T[]> {
  const todos: T[] = [];
  for await (const evento of eventos) {
    todos.push(evento);
  }
  return todos;
}

const FIN: Fin = {
  respuesta: [{ texto: 'Diez días.', citas: [1] }],
  fuentes: [],
  sin_fuente: false,
  uso: { tokens_entrada: 5000, tokens_salida: 800, costo_usd: 0.036 },
};

describe('leerSse', () => {
  it('arma un evento partido entre dos chunks', async () => {
    const eventos = await juntar(
      leerSse(cuerpo('event: delta\ndata: {"texto":"Ho', 'la"}\n\nevent: fin\ndata: {}\n\n')),
    );
    expect(eventos).toEqual([
      { evento: 'delta', datos: '{"texto":"Hola"}' },
      { evento: 'fin', datos: '{}' },
    ]);
  });

  it('no rompe un carácter UTF-8 partido entre chunks', async () => {
    const bytes = codificador.encode('data: atención\n\n');
    const medio = bytes.indexOf(0xc3) + 1; // entre los dos bytes de la ó
    const eventos = await juntar(leerSse(cuerpo(bytes.slice(0, medio), bytes.slice(medio))));
    expect(eventos).toEqual([{ evento: 'message', datos: 'atención' }]);
  });

  it('acepta \\r\\n partido entre chunks, ignora comentarios y une las líneas data', async () => {
    const eventos = await juntar(
      leerSse(cuerpo(': ping\r\n\r\nevent: fin\r\ndata: a\r', '\ndata: b\r\n\r\n')),
    );
    expect(eventos).toEqual([{ evento: 'fin', datos: 'a\nb' }]);
  });
});

describe('Api.preguntar', () => {
  let api: Api;

  beforeEach(() => {
    api = TestBed.inject(Api);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('entrega los deltas y el fin en orden', async () => {
    const fetchFalso = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        cuerpo(
          'event: delta\ndata: {"texto":"Diez"}\n\n',
          'event: delta\ndata: {"texto":" días."}\n\n',
          `event: fin\ndata: ${JSON.stringify(FIN)}\n\n`,
        ),
      ),
    );
    const senal = new AbortController().signal;
    expect(await juntar(api.preguntar('¿Qué plazo hay?', senal))).toEqual([
      { tipo: 'delta', texto: 'Diez' },
      { tipo: 'delta', texto: ' días.' },
      { tipo: 'fin', fin: FIN },
    ]);
    const [url, opciones] = fetchFalso.mock.calls[0];
    expect(url).toBe('/preguntar');
    expect(opciones?.method).toBe('POST');
    expect(opciones?.signal).toBe(senal);
    expect(JSON.parse(opciones?.body as string)).toEqual({ pregunta: '¿Qué plazo hay?' });
  });

  it('un evento error lanza su mensaje', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        cuerpo(
          'event: delta\ndata: {"texto":"El plazo"}\n\n',
          'event: error\ndata: {"mensaje":"DeepSeek no respondió."}\n\n',
        ),
      ),
    );
    await expect(juntar(api.preguntar('¿Qué plazo hay?', new AbortController().signal))).rejects.toThrow(
      'DeepSeek no respondió.',
    );
  });

  it('un stream que termina sin fin es un error', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(cuerpo('event: delta\ndata: {"texto":"El plazo"}\n\n')),
    );
    await expect(juntar(api.preguntar('¿Qué plazo hay?', new AbortController().signal))).rejects.toThrow(
      'La conexión se cortó antes de terminar la respuesta.',
    );
  });

  it('traduce el 422, la falta de conexión y el 502 del proxy a textos para mostrar', async () => {
    const fetchFalso = vi.spyOn(globalThis, 'fetch');
    fetchFalso.mockResolvedValueOnce(new Response('{"detail":[]}', { status: 422 }));
    await expect(juntar(api.preguntar('¿?', new AbortController().signal))).rejects.toThrow(
      'La pregunta debe tener entre 3 y 500 caracteres.',
    );
    fetchFalso.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    await expect(juntar(api.preguntar('¿Qué plazo hay?', new AbortController().signal))).rejects.toThrow(
      'No se pudo conectar con el servidor.',
    );
    fetchFalso.mockResolvedValueOnce(new Response('', { status: 502 }));
    await expect(juntar(api.preguntar('¿Qué plazo hay?', new AbortController().signal))).rejects.toThrow(
      'No se pudo conectar con el servidor.',
    );
    fetchFalso.mockResolvedValueOnce(new Response('', { status: 504 }));
    await expect(juntar(api.preguntar('¿Qué plazo hay?', new AbortController().signal))).rejects.toThrow(
      'El servidor respondió con el error 504.',
    );
  });

  it('cancelar corta la lectura con AbortError', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      async (_url, opciones) =>
        new Response(
          new ReadableStream({
            start(controlador) {
              controlador.enqueue(codificador.encode('event: delta\ndata: {"texto":"Diez"}\n\n'));
              const senal = opciones!.signal!;
              senal.addEventListener('abort', () => controlador.error(senal.reason));
            },
          }),
        ),
    );
    const controlador = new AbortController();
    const eventos = api.preguntar('¿Qué plazo hay?', controlador.signal);
    expect((await eventos.next()).value).toEqual({ tipo: 'delta', texto: 'Diez' });
    const siguiente = eventos.next();
    controlador.abort();
    await expect(siguiente).rejects.toMatchObject({ name: 'AbortError' });
  });
});

describe('Api.listarDocumentos', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('pide las normas una vez y vuelve a pedirlas tras un error', async () => {
    const api = TestBed.inject(Api);
    const fetchFalso = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response('{}', { status: 503 }))
      .mockResolvedValue(new Response('[]'));
    await expect(api.listarDocumentos()).rejects.toThrow('El servidor respondió con el error 503.');
    expect(await api.listarDocumentos()).toEqual([]);
    expect(await api.listarDocumentos()).toEqual([]);
    expect(fetchFalso).toHaveBeenCalledTimes(2);
  });
});
