"""CLI del proyecto: python -m normativa_cmf <comando>."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import psycopg

from normativa_cmf import busqueda, config, embeddings, indice, ingesta, respuesta

MANIFIESTO = Path("fuentes/fuentes.csv")
ESQUEMA = Path("sql/esquema.sql")
CARPETA_PDF = Path("data/pdf")
CARPETA_MD = Path("data/md")
COBERTURA_MINIMA = 0.99
PREGUNTAS = Path("eval/preguntas.jsonl")
K_RECALL = 5
PUERTO = 8000  # el de web/proxy.conf.json


def salud() -> int:
    """Conecta a DATABASE_URL y verifica que pgvector esté disponible."""
    try:
        with psycopg.connect(config.DATABASE_URL, connect_timeout=5) as conexion:
            version = conexion.execute("show server_version").fetchone()[0]
            pgvector = conexion.execute(
                "select default_version from pg_available_extensions where name = 'vector'"
            ).fetchone()
    except psycopg.Error as error:
        print(f"ERROR Postgres: {error}", file=sys.stderr)
        return 1
    if pgvector is None:
        print(f"ERROR Postgres {version} responde, pero no tiene pgvector", file=sys.stderr)
        return 1
    print(f"Postgres {version} con pgvector {pgvector[0]} disponible: ok")
    return 0


def indexar(fuentes: list[ingesta.Fuente]) -> int:
    """Aplica el esquema y carga en Postgres las normas que faltan o cambiaron de PDF."""
    fallidas = 0
    try:
        with psycopg.connect(config.DATABASE_URL, autocommit=True, connect_timeout=5) as conexion:
            indice.aplicar_esquema(conexion, ESQUEMA)
            for fuente in fuentes:
                try:
                    pdf = CARPETA_PDF / f"{fuente.stem}.pdf"
                    print(indice.indexar(conexion, fuente, pdf, CARPETA_MD))
                except ingesta.ErrorIngesta as error:
                    print(f"ERROR {error}", file=sys.stderr)
                    fallidas += 1
    except psycopg.Error as error:
        print(f"ERROR Postgres: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1
    return 1 if fallidas else 0


def leer_preguntas(normas: set[str]) -> list[dict]:
    """Las preguntas de PREGUNTAS. ValueError con el número de línea si alguna no sirve.

    Cada línea trae "pregunta", "norma" (del manifiesto) y "paginas", donde está la respuesta; una
    pregunta fuera de alcance trae "norma": null y "paginas": [].
    """
    preguntas = []
    for numero, linea in enumerate(PREGUNTAS.read_text(encoding="utf-8").splitlines(), start=1):
        if not linea.strip():
            continue
        try:
            pregunta = json.loads(linea)
            texto, norma, paginas = pregunta["pregunta"], pregunta["norma"], pregunta["paginas"]
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"{PREGUNTAS}:{numero}: {error!r}") from error
        if not isinstance(texto, str) or not texto.strip():
            raise ValueError(f"{PREGUNTAS}:{numero}: falta el texto de la pregunta")
        if norma is None and paginas == []:
            pass
        elif not isinstance(norma, str) or norma not in normas:
            raise ValueError(f"{PREGUNTAS}:{numero}: la norma {norma!r} no está en {MANIFIESTO}")
        elif (
            not isinstance(paginas, list)
            or not paginas
            or not all(type(p) is int and p > 0 for p in paginas)
        ):
            raise ValueError(f"{PREGUNTAS}:{numero}: paginas debe ser una lista de páginas")
        preguntas.append(pregunta)
    return preguntas


def servir() -> int:
    """Carga bge-m3 y sirve la API y el front en http://127.0.0.1:PUERTO."""
    import uvicorn  # perezoso, como la app: los demás comandos no cargan FastAPI

    from normativa_cmf.api import app

    print("Cargando BAAI/bge-m3…")
    try:
        embeddings.embeber(["calentar el modelo"])
    except ImportError as error:
        print(f"ERROR {error}: falta el grupo modelo (uv sync --group modelo)", file=sys.stderr)
        return 1
    uvicorn.run(app, host="127.0.0.1", port=PUERTO)
    return 0


def evaluar(fuentes: list[ingesta.Fuente], respuestas: bool = False) -> int:
    """Mide recall@K_RECALL y MRR de las preguntas de PREGUNTAS con cada modo de búsqueda y la
    similitud máxima de la híbrida contra respuesta.UMBRAL. Con `respuestas`, mide además la
    cita correcta, el rechazo correcto y el costo de DeepSeek, sin thinking y con thinking."""
    if respuestas and not config.DEEPSEEK_API_KEY:
        print("ERROR evaluar --respuestas necesita DEEPSEEK_API_KEY", file=sys.stderr)
        return 1
    try:
        preguntas = leer_preguntas({f.norma for f in fuentes})
    except (OSError, ValueError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1
    dentro = [p for p in preguntas if p["norma"]]
    if not dentro:
        print(f"ERROR {PREGUNTAS} no tiene preguntas con norma esperada", file=sys.stderr)
        return 1
    vectores = embeddings.embeber([p["pregunta"] for p in preguntas])
    aciertos = dict.fromkeys(busqueda.MODOS, 0)
    reciprocos = dict.fromkeys(busqueda.MODOS, 0.0)
    hibridas = []  # los resultados de la híbrida por pregunta, los que recibe la respuesta
    try:
        with psycopg.connect(config.DATABASE_URL, connect_timeout=5) as conexion:
            for pregunta, vector in zip(preguntas, vectores, strict=True):
                # Una pregunta fuera de alcance solo entra en el umbral y en las respuestas.
                for modo in busqueda.MODOS if pregunta["norma"] else ["hibrida"]:
                    resultados = busqueda.buscar(conexion, pregunta["pregunta"], vector, modo)
                    if modo == "hibrida":
                        hibridas.append(resultados)
                    rango = next(
                        (
                            n
                            for n, r in enumerate(resultados, start=1)
                            if r.norma == pregunta["norma"] and r.pagina in pregunta["paginas"]
                        ),
                        None,
                    )
                    if rango:
                        aciertos[modo] += rango <= K_RECALL
                        reciprocos[modo] += 1 / rango
    except psycopg.Error as error:
        print(f"ERROR Postgres: {error}", file=sys.stderr)
        return 1
    print(
        f"{len(dentro)} preguntas con norma esperada; {len(preguntas) - len(dentro)} fuera de "
        "alcance, que no entran en estas métricas.\n"
    )
    print(f"| Búsqueda | recall@{K_RECALL} | MRR (top {busqueda.LIMITE}) |")
    print("|---|---|---|")
    for modo in busqueda.MODOS:
        recall = f"{aciertos[modo] / len(dentro):.2f}".replace(".", ",")
        mrr = f"{reciprocos[modo] / len(dentro):.2f}".replace(".", ",")
        print(f"| {modo} | {recall} | {mrr} |")

    maximas = [max((r.similitud for r in h), default=0.0) for h in hibridas]
    con = [m for p, m in zip(preguntas, maximas, strict=True) if p["norma"]]
    fuera = [m for p, m in zip(preguntas, maximas, strict=True) if not p["norma"]]
    umbral = respuesta.UMBRAL
    print(
        f"\nSimilitud máxima de la híbrida: con norma, {_rango(con)}; fuera de alcance, "
        f"{_rango(fuera)}.\nUmbral {_coma(umbral)}: deja sin fuente, sin llamar a DeepSeek, "
        f"{sum(m < umbral for m in fuera)} de {len(fuera)} fuera de alcance y "
        f"{sum(m < umbral for m in con)} de {len(con)} con norma."
    )
    if respuestas:
        _evaluar_respuestas(preguntas, hibridas)
    return 0


def _evaluar_respuestas(preguntas: list[dict], hibridas: list[list[busqueda.Resultado]]) -> None:
    """Cita correcta: la respuesta cita la norma esperada. Rechazo correcto: una pregunta fuera
    de alcance termina sin fuente. Un ErrorRespuesta cuenta como fallo y se informa."""
    dentro = sum(1 for p in preguntas if p["norma"])
    print(
        "\n| thinking | cita correcta | rechazo correcto | errores | costo total (US$) "
        "| costo por pregunta (US$) |\n|---|---|---|---|---|---|"
    )
    for thinking in (False, True):
        citas = rechazos = errores = 0
        costo = 0.0
        for pregunta, resultados in zip(preguntas, hibridas, strict=True):
            try:
                fin = asyncio.run(_fin(pregunta["pregunta"], resultados, thinking))
            except respuesta.ErrorRespuesta as error:
                print(f"ERROR {pregunta['pregunta']!r}: {error}", file=sys.stderr)
                errores += 1
                continue
            costo += fin["uso"]["costo_usd"]
            if pregunta["norma"]:
                citas += any(f["norma"] == pregunta["norma"] for f in fin["fuentes"])
            else:
                rechazos += fin["sin_fuente"]
        print(
            f"| {'activado' if thinking else 'desactivado'} | {_coma(citas / dentro)} "
            f"| {rechazos} de {len(preguntas) - dentro} | {errores} | {_coma(costo, 4)} "
            f"| {_coma(costo / len(preguntas), 4)} |"
        )


async def _fin(pregunta: str, resultados: list[busqueda.Resultado], thinking: bool) -> dict:
    async for tipo, datos in respuesta.responder(
        pregunta, resultados, respuesta.UMBRAL, thinking=thinking
    ):
        if tipo == "fin":
            return datos
    raise respuesta.ErrorRespuesta("la respuesta terminó sin evento fin")


def _coma(valor: float, decimales: int = 2) -> str:
    return f"{valor:.{decimales}f}".replace(".", ",")


def _rango(valores: list[float]) -> str:
    return f"de {_coma(min(valores))} a {_coma(max(valores))}" if valores else "sin preguntas"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m normativa_cmf", description=__doc__)
    comandos = parser.add_subparsers(dest="comando", required=True)
    comandos.add_parser(
        "descargar", help="descarga a data/pdf/ los PDF del manifiesto y verifica su sha256"
    )
    comandos.add_parser(
        "convertir", help="convierte con pdf2md --audit los PDF de data/pdf/ a data/md/"
    )
    comandos.add_parser(
        "indexar",
        help="aplica sql/esquema.sql y carga en Postgres las normas de data/md/ con sus embeddings",
    )
    evaluar_parser = comandos.add_parser(
        "evaluar",
        help="mide recall@5 y MRR de eval/preguntas.jsonl con búsqueda por vector, texto e híbrida"
        " y la similitud contra el umbral de sin fuente",
    )
    evaluar_parser.add_argument(
        "--respuestas",
        action="store_true",
        help="mide también cita correcta, rechazo correcto y costo de DeepSeek, sin thinking y "
        "con thinking (necesita DEEPSEEK_API_KEY; cuesta tokens)",
    )
    comandos.add_parser(
        "salud", help="verifica la conexión a Postgres y que pgvector esté disponible"
    )
    comandos.add_parser(
        "servir", help="carga bge-m3 y sirve la API y web/dist/web/browser/ en 127.0.0.1:8000"
    )
    argumentos = parser.parse_args(argv)
    comando = argumentos.comando
    if comando == "salud":
        return salud()
    if comando == "servir":
        return servir()

    try:
        fuentes = ingesta.leer_manifiesto(MANIFIESTO)
    except (OSError, ValueError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1
    if not fuentes:
        print(f"{MANIFIESTO} no tiene normas por procesar.")
        return 0
    if comando == "indexar":
        return indexar(fuentes)
    if comando == "evaluar":
        return evaluar(fuentes, argumentos.respuestas)
    fallidas = 0
    for fuente in fuentes:
        try:
            if comando == "descargar":
                _, sha256 = ingesta.descargar(fuente, CARPETA_PDF)
                print(
                    f"{fuente.norma}: ok"
                    if fuente.sha256
                    else f"{fuente.norma}: sin sha256 en el manifiesto; agrega {sha256}"
                )
            else:
                cobertura = ingesta.convertir(CARPETA_PDF / f"{fuente.stem}.pdf", CARPETA_MD)
                bajo = cobertura < COBERTURA_MINIMA
                aviso = (
                    f" (bajo el mínimo {COBERTURA_MINIMA:.0%}: revisa la conversión o anota el "
                    "motivo en excluir)"
                )
                print(f"{fuente.norma}: cobertura {cobertura:.2%}{aviso if bajo else ''}")
                fallidas += bajo
        except ingesta.ErrorIngesta as error:
            print(f"ERROR {error}", file=sys.stderr)
            fallidas += 1
    return 1 if fallidas else 0


if __name__ == "__main__":
    sys.exit(main())
