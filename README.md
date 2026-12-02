# normativa-cmf-rag

Buscador de normativa pública de la CMF (Comisión para el Mercado Financiero de Chile) con respuestas generadas por Claude que siempre citan la fuente: la norma y la página del PDF. Si la respuesta no está en las normas cargadas, lo dice en vez de inventarla.

> Herramienta de consulta, no asesoría legal. Verifica la vigencia en cmfchile.cl.

## Estado

En construcción. Están el corpus (30 normas de la CMF sobre bancos, cooperativas y emisores de tarjetas frente a sus clientes, descargadas y convertidas), la descarga con verificación de `sha256`, la conversión con pdf2md, la fragmentación por página y sección, la respuesta de Claude en streaming con citas, Postgres con pgvector en Docker con el esquema y la indexación idempotente, la búsqueda híbrida (vectores y texto completo fusionados por RRF) con la evaluación de la recuperación, y el front en Angular (`web/`): preguntar, explorador de normas, visor de páginas e historial. Faltan la API con FastAPI y la evaluación de las respuestas.

## Requisitos

- Python 3.13 y [uv](https://docs.astral.sh/uv/).
- El comando `pdf2md` en el `PATH`, para convertir los PDF. pdf2md es un proyecto propio sin publicar.
- Node LTS (22.22.3 o más, 24.15 o más, o 26), para el front.
- Docker con Compose, para Postgres con pgvector.
- Una clave de la API de Anthropic, para las respuestas de Claude: copia `.env.example` a `.env` (fuera de git), completa `ANTHROPIC_API_KEY` y corre con `uv run --env-file .env …`, porque nada carga `.env` solo.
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

El detalle y la configuración elegida están en [eval/RESULTADOS.md](eval/RESULTADOS.md).

## Desarrollo

```bash
uv run ruff check
uv run ruff format --check
uv run pytest
```

Los tests no llaman a Claude ni descargan el modelo de embeddings. Los de `tests/test_indice.py` y los de `buscar` en `tests/test_busqueda.py` usan el Postgres de `DATABASE_URL` en un esquema que descartan al terminar, y se saltan si no hay base.

## Front

Angular en `web/`, una SPA compilada a estáticos, con tres vistas: preguntar (la respuesta llega en streaming y se puede cancelar), las normas cargadas con su visor de páginas y el historial de las últimas 20 preguntas, guardado solo en el navegador.

```bash
cd web
npm ci
npm start                    # http://localhost:4200, con proxy de la API a http://localhost:8000
npm run build                # estáticos en web/dist/web/browser/
npm test -- --watch=false    # Vitest, sin navegador
```

## Licencia

MIT, ver [LICENSE](LICENSE). Los documentos de la CMF no forman parte del repositorio.
