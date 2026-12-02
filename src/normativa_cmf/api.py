"""API HTTP: la pregunta en SSE, las normas cargadas, las imágenes de página y el front."""

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Annotated, Any

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from psycopg.rows import dict_row
from pydantic import BaseModel, StringConstraints

from normativa_cmf import busqueda, config, embeddings, respuesta
from normativa_cmf.busqueda import Resultado
from normativa_cmf.ingesta import Fuente

CARPETA_MD = Path("data/md")
ESTATICOS = Path("web/dist/web/browser")

app = FastAPI(title="normativa-cmf-rag")


class Pregunta(BaseModel):
    pregunta: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


def _conectar() -> psycopg.Connection:
    return psycopg.connect(config.DATABASE_URL, connect_timeout=5)


@app.post("/preguntar")
async def preguntar(entrada: Pregunta) -> StreamingResponse:
    """Los eventos de respuesta.responder en SSE; ErrorRespuesta llega como evento error."""
    try:
        resultados = await asyncio.to_thread(_buscar, entrada.pregunta)
    except psycopg.Error as error:
        raise HTTPException(503, f"Postgres no responde: {error}") from error
    return StreamingResponse(
        _sse(entrada.pregunta, resultados),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


def _buscar(pregunta: str) -> list[Resultado]:
    (vector,) = embeddings.embeber([pregunta])
    with _conectar() as conexion:
        return busqueda.buscar(conexion, pregunta, vector)


async def _sse(pregunta: str, resultados: Sequence[Resultado]) -> AsyncIterator[str]:
    # Si el cliente corta, Starlette cancela este generador y responder cierra el stream.
    try:
        async for tipo, datos in respuesta.responder(pregunta, resultados, respuesta.UMBRAL):
            yield _evento(tipo, datos)
    except respuesta.ErrorRespuesta as error:
        yield _evento("error", {"mensaje": str(error)})


def _evento(tipo: str, datos: dict[str, Any]) -> str:
    return f"event: {tipo}\ndata: {json.dumps(datos, ensure_ascii=False)}\n\n"


@app.get("/documentos")
def documentos() -> list[dict[str, Any]]:
    """Las normas cargadas, sin paginación: son 30 a 50."""
    try:
        with _conectar() as conexion:
            return (
                conexion.cursor(row_factory=dict_row)
                .execute(
                    "select id, tipo, numero, anio, titulo, url, paginas from documentos"
                    " order by tipo, anio, numero"
                )
                .fetchall()
            )
    except psycopg.Error as error:
        raise HTTPException(503, f"Postgres no responde: {error}") from error


@app.get("/paginas/{documento_id}/{pagina}.png")
def pagina(documento_id: int, pagina: int) -> FileResponse:
    """El PNG que generó pdf2md; la ruta sale de la fila de la norma, no del texto de la URL."""
    try:
        with _conectar() as conexion:
            fila = conexion.execute(
                "select tipo, numero, anio from documentos where id = %s", (documento_id,)
            ).fetchone()
    except psycopg.Error as error:
        raise HTTPException(503, f"Postgres no responde: {error}") from error
    if fila:
        stem = Fuente(*fila, titulo="", url="", sha256="").stem
        archivo = CARPETA_MD / stem / "pages" / f"page_{pagina:04d}.png"
        if pagina > 0 and archivo.is_file():
            return FileResponse(archivo)
    raise HTTPException(404, "No existe esa página.")


@app.get("/salud")
def salud() -> JSONResponse:
    """Base conectada, modelo de embeddings cargado y cantidad de documentos; 503 sin base."""
    try:
        with _conectar() as conexion:
            cantidad = conexion.execute("select count(*) from documentos").fetchone()[0]
    except psycopg.Error:
        cantidad = None
    cuerpo = {"base": cantidad is not None, "modelo": embeddings.cargado(), "documentos": cantidad}
    return JSONResponse(cuerpo, status_code=200 if cantidad is not None else 503)


@app.get("/{ruta:path}")
def estatico(ruta: str) -> FileResponse:
    """Los estáticos de la build de Angular; lo que no es archivo da index.html, para que un
    enlace directo como /normas/12/3 cargue la app. Sin build, 404: pytest no necesita Node."""
    raiz = ESTATICOS.resolve()
    archivo = (raiz / ruta).resolve()
    if ruta and archivo.is_file() and archivo.is_relative_to(raiz):
        return FileResponse(archivo)
    if (raiz / "index.html").is_file():
        return FileResponse(raiz / "index.html")
    raise HTTPException(404, f"Sin la build del front en {ESTATICOS}: cd web && npm run build.")
