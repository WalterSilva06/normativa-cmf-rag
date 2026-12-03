# normativa-cmf-rag

Buscador de normativa pública de la CMF (Comisión para el Mercado Financiero de Chile) con respuestas generadas por DeepSeek que siempre citan la fuente: la norma y la página del PDF. Si la respuesta no está en las normas cargadas, lo dice en vez de inventarla.

> Herramienta de consulta, no asesoría legal. Verifica la vigencia en cmfchile.cl.

![Una pregunta sobre servicios inherentes a una operación de crédito: la respuesta llega en streaming con sus citas, se elige la cita [2] y el panel muestra el texto citado de la NCG 484/2022 y la página del PDF.](docs/demo.gif)

No hay demo en línea, porque cada pregunta gasta saldo de la API de DeepSeek. Las secciones siguientes explican cómo correrlo localmente.

DeepSeek se eligió solo por precio: cada pregunta cuesta unos US$0,0014 (ver [Evaluación](#evaluación)). Para preguntas sobre documentos suelen preferirse modelos como Gemini, que este proyecto no probó.

## Estado

Funciona de punta a punta en local. Incluye el corpus (30 normas de la CMF sobre bancos, cooperativas y emisores de tarjetas frente a sus clientes, descargadas y convertidas), la descarga con verificación de `sha256`, la conversión con pdf2md, la fragmentación por página y sección, la respuesta de DeepSeek en streaming con citas, Postgres con pgvector en Docker con el esquema y la indexación idempotente, la búsqueda híbrida (vectores y texto completo fusionados por RRF) con la evaluación de la recuperación y el umbral de sin fuente calibrado, la evaluación de las respuestas de DeepSeek (cita correcta, rechazo correcto y costo), la API con FastAPI y el front en Angular (`web/`): preguntar, explorador de normas, visor de páginas e historial.

## Requisitos

- Python 3.13 y [uv](https://docs.astral.sh/uv/).
- El comando `pdf2md` en el `PATH`, para convertir los PDF. pdf2md es un proyecto propio sin publicar.
- Node LTS (22.22.3 o más, 24.15 o más, o 26), para el front.
- Docker con Compose, para Postgres con pgvector.
- Una clave de la API de DeepSeek, para las respuestas: se saca en platform.deepseek.com/api_keys y funciona con saldo prepagado. Copia `.env.example` a `.env` (fuera de git), completa `DEEPSEEK_API_KEY` y corre con `uv run --env-file .env …`, porque nada carga `.env` solo.
- `DATABASE_URL`, la conexión a Postgres: sin ella se usa la base de `docker-compose.yml`, el mismo valor de `.env.example`.

## Base de datos

`docker-compose.yml` levanta Postgres 17 con pgvector en `127.0.0.1:5432`, con los datos en un volumen de Docker. `docker compose ps` lo muestra `healthy` cuando acepta conexiones.

```bash
docker compose up -d
uv run python -m normativa_cmf salud   # conecta a DATABASE_URL y verifica que pgvector esté disponible
```

`salud` sale con código 1 si no puede conectarse o si la base no tiene pgvector.

## Corpus

`fuentes/fuentes.csv` es la única lista de documentos del corpus, con las columnas `tipo,numero,anio,titulo,url,sha256,excluir`:

- `tipo`: `NCG`, `CIR` u `OFC`.
- `sha256`: el hash del PDF. Si la CMF reemplaza el archivo, `descargar` falla con un mensaje claro. Si va vacío, `descargar` informa el hash para anotarlo.
- `excluir`: vacío, o el motivo para dejar la norma fuera (por ejemplo, PDF escaneado sin texto).

Los PDF no se versionan: se descargan a `data/pdf/` y su conversión queda en `data/md/`, ambas fuera de git.

```bash
uv sync
uv run python -m normativa_cmf descargar   # PDF del manifiesto a data/pdf/, con su sha256 verificado
uv run python -m normativa_cmf convertir   # pdf2md --audit a data/md/, con la cobertura de cada norma
```

`convertir` sale con código 1 si alguna norma queda bajo el 99 % de cobertura: se revisa la conversión o se anota el motivo en `excluir`.

## Modelo de embeddings

`uv sync --group modelo` instala sentence-transformers y torch para `BAAI/bge-m3`, que descarga unos 2 GB la primera vez. Un `uv sync` sin `--group modelo` los desinstala.

## Índice

`indexar` aplica `sql/esquema.sql`, que solo crea lo que falta, y carga en Postgres cada norma de `data/md/` con sus fragmentos y los embeddings de bge-m3. Necesita el grupo `modelo` y la base de `docker compose up -d`.

```bash
uv run python -m normativa_cmf indexar   # por norma: los fragmentos y el más largo en tokens de bge-m3
```

Una norma cuyo PDF tiene el mismo `sha256` que la ya cargada se salta sin calcular embeddings, así que correrlo de nuevo no duplica nada; con otro `sha256`, se reemplaza en una transacción. Tras cambiar la fragmentación, `docker compose exec db psql -U normativa -c "truncate documentos cascade"` fuerza la recarga. `indexar` sale con código 1 si alguna norma falla.

## Evaluación

`eval/preguntas.jsonl` tiene las preguntas de prueba, una por línea: `pregunta`, la `norma` y las `paginas` donde está la respuesta, o `"norma": null` y `"paginas": []` si la pregunta está fuera del corpus. `evaluar` busca cada pregunta con vectores, con texto completo y con la híbrida, y mide recall@5 y MRR. Necesita el grupo `modelo` y el índice cargado.

```bash
uv run python -m normativa_cmf evaluar
```

| Búsqueda | recall@5 | MRR (top 8) |
|---|---|---|
| vector | 0,81 | 0,60 |
| texto | 0,77 | 0,57 |
| hibrida | 0,85 | 0,65 |

`evaluar` informa también la similitud máxima de la híbrida en las preguntas con norma y en las fuera de alcance, y cuántas de cada grupo deja sin fuente `UMBRAL` (en `respuesta.py`), sin llamar a DeepSeek. Con `--respuestas` mide además la cita correcta (la respuesta cita la norma esperada), el rechazo correcto (una pregunta fuera de alcance termina sin fuente) y el costo, con `thinking` desactivado y activado. Necesita `DEEPSEEK_API_KEY` y cuesta unos centavos de dólar por corrida, así que no corre en CI.

```bash
uv run --env-file .env python -m normativa_cmf evaluar --respuestas
```

| thinking | cita correcta | rechazo correcto | costo por pregunta (US$) |
|---|---|---|---|
| desactivado | 0,85 | 5 de 5 | 0,0014 |
| activado | 0,92 | 4 de 5 | 0,0016 |

La respuesta va sin `thinking`: rechaza las 5 preguntas fuera de alcance y es la más barata.

El detalle, el umbral y la configuración elegida están en [eval/RESULTADOS.md](eval/RESULTADOS.md).

## API

`servir` carga bge-m3 y levanta la API en `http://127.0.0.1:8000`, que sirve también el front compilado. Necesita el grupo `modelo`, el índice cargado y, para las respuestas, `DEEPSEEK_API_KEY`.

```bash
uv run --env-file .env python -m normativa_cmf servir
```

| Método y ruta | Qué hace |
|---|---|
| `POST /preguntar` | `{"pregunta": "…"}` de 3 a 500 caracteres (422 si no). Responde `text/event-stream` con eventos `delta` (`{"texto"}`, el texto a medida que llega), `fin` (`respuesta`, `fuentes`, `sin_fuente` y `uso` con tokens y costo en US$) y `error` (`{"mensaje"}`). Si ningún fragmento llega al umbral, solo `fin` sin fuente, sin llamar a DeepSeek |
| `GET /documentos` | Las normas cargadas: `id`, `tipo`, `numero`, `anio`, `titulo`, `url` y `paginas` |
| `GET /paginas/{id}/{pagina}.png` | La imagen de la página que generó pdf2md en `data/md/`; 404 si no existe |
| `GET /salud` | Si la base responde, si bge-m3 está cargado y cuántas normas hay; 503 sin base |
| Cualquier otra ruta `GET` | Los estáticos de `web/dist/web/browser/`; una ruta que no es archivo devuelve `index.html`, para que un enlace directo como `/normas/12/3` cargue la app |

La respuesta usa `deepseek-flash` con el SDK `anthropic` en la URL compatible de DeepSeek, con `thinking` desactivado. Los 8 fragmentos de la búsqueda van numerados en el mensaje y la respuesta los cita con `[n]`: cada número válido pasa a ser una fuente, numerada por orden de aparición, y uno fuera de rango se descarta. El costo se calcula con el precio de horario punta de DeepSeek, la cota alta.

## Desarrollo

```bash
uv run ruff check
uv run ruff format --check
uv run pytest
```

Los tests no llaman a DeepSeek ni descargan el modelo de embeddings. Los de `tests/test_indice.py`, los de `buscar` en `tests/test_busqueda.py` y los de `/documentos`, `/paginas` y `/salud` con base en `tests/test_api.py` usan el Postgres de `DATABASE_URL` en un esquema que descartan al terminar, y se saltan si no hay base. En CI, donde el job `pruebas` levanta `pgvector/pgvector:pg17` como servicio, fallan en vez de saltarse.

## Front

Angular en `web/`, una SPA compilada a estáticos, con tres vistas: preguntar (la respuesta llega en streaming y se puede cancelar), las normas cargadas con su visor de páginas y el historial de las últimas 20 preguntas, guardado solo en el navegador.

```bash
cd web
npm ci
npm start                    # http://localhost:4200, con proxy de la API a http://localhost:8000
npm run build                # estáticos en web/dist/web/browser/
npm test -- --watch=false    # Vitest, sin navegador
```

El proxy necesita `servir` corriendo: sin él responde 502 y la app avisa que no se pudo conectar con el servidor.

Con la build hecha, `servir` sirve el front y la API juntos en `http://127.0.0.1:8000`. El sistema visual (colores, tipografía, componentes y movimiento) está en [DESIGN.md](DESIGN.md).

## Licencia

MIT, ver [LICENSE](LICENSE). Los documentos de la CMF no forman parte del repositorio. Las fuentes de `web/src/fuentes/` (Source Serif 4 e IBM Plex Mono) van con su propia licencia, la SIL Open Font License 1.1 (`OFL-*.txt` en esa carpeta).
