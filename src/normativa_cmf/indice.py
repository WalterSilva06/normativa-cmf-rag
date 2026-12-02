"""Índice en Postgres: el esquema y la carga idempotente de cada norma con sus fragmentos."""

import hashlib
import json
from pathlib import Path

import psycopg

from normativa_cmf import embeddings, ingesta
from normativa_cmf.ingesta import ErrorIngesta, Fuente


def aplicar_esquema(conexion: psycopg.Connection, ruta: Path) -> None:
    """Corre el script del esquema, que solo crea lo que falta."""
    conexion.execute(ruta.read_text(encoding="utf-8"))


def indexar(conexion: psycopg.Connection, fuente: Fuente, pdf: Path, carpeta_md: Path) -> str:
    """Carga la norma con sus fragmentos y embeddings. Devuelve la línea para mostrar.

    Si su PDF tiene el sha256 de un documento ya cargado, la salta sin embeber. Si no, la carga
    en una transacción que antes borra la misma norma, con sus fragmentos en cascada.
    """
    try:
        sha256 = hashlib.sha256(pdf.read_bytes()).hexdigest()
    except OSError as error:
        raise ErrorIngesta(f"{fuente.norma}: {error}; corre antes `descargar`") from error
    if conexion.execute("select 1 from documentos where sha256 = %s", (sha256,)).fetchone():
        return f"{fuente.norma}: sin cambios"
    carpeta = carpeta_md / fuente.stem
    try:
        totales = json.loads((carpeta / "audit.json").read_text(encoding="utf-8"))["totals"]
        paginas, cobertura = int(totales["pages"]), float(totales["coverage"])
        markdown = (carpeta / f"{fuente.stem}.md").read_text(encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ErrorIngesta(
            f"{fuente.norma}: no se pudo leer su conversión en {carpeta} ({error!r}); corre antes "
            "`convertir`"
        ) from error
    try:
        fragmentos = ingesta.fragmentar(markdown)
    except ValueError as error:
        raise ErrorIngesta(f"{fuente.norma}: {error}") from error
    if not fragmentos:
        raise ErrorIngesta(
            f"{fuente.norma}: la conversión no tiene texto; anota el motivo en excluir"
        )
    textos = [ingesta.texto_para_embedding(fuente.norma, f) for f in fragmentos]
    vectores = embeddings.embeber(textos)
    tokens = embeddings.contar_tokens(textos)
    with conexion.transaction():
        conexion.execute(
            "delete from documentos where tipo = %s and numero = %s and anio = %s",
            (fuente.tipo, fuente.numero, fuente.anio),
        )
        documento_id = conexion.execute(
            "insert into documentos (tipo, numero, anio, titulo, url, sha256, paginas, cobertura)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s) returning id",
            (
                fuente.tipo,
                fuente.numero,
                fuente.anio,
                fuente.titulo,
                fuente.url,
                sha256,
                paginas,
                cobertura,
            ),
        ).fetchone()[0]
        with conexion.cursor() as cursor:
            cursor.executemany(
                "insert into fragmentos (documento_id, orden, seccion, pagina, texto, embedding)"
                " values (%s, %s, %s, %s, %s, %s::vector)",
                [
                    (documento_id, f.orden, f.seccion, f.pagina, f.texto, str(vector))
                    for f, vector in zip(fragmentos, vectores, strict=True)
                ],
            )
    return f"{fuente.norma}: {len(fragmentos)} fragmentos, el más largo de {max(tokens)} tokens"
