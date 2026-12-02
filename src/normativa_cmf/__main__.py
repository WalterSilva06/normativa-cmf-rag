"""CLI del proyecto: python -m normativa_cmf <comando>."""

import argparse
import json
import sys
from pathlib import Path

import psycopg

from normativa_cmf import busqueda, config, embeddings, indice, ingesta

MANIFIESTO = Path("fuentes/fuentes.csv")
ESQUEMA = Path("sql/esquema.sql")
CARPETA_PDF = Path("data/pdf")
CARPETA_MD = Path("data/md")
COBERTURA_MINIMA = 0.99
PREGUNTAS = Path("eval/preguntas.jsonl")
K_RECALL = 5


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


def evaluar(fuentes: list[ingesta.Fuente]) -> int:
    """Mide recall@K_RECALL y MRR de las preguntas de PREGUNTAS con cada modo de búsqueda."""
    try:
        preguntas = leer_preguntas({f.norma for f in fuentes})
    except (OSError, ValueError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1
    dentro = [p for p in preguntas if p["norma"]]
    if not dentro:
        print(f"ERROR {PREGUNTAS} no tiene preguntas con norma esperada", file=sys.stderr)
        return 1
    vectores = embeddings.embeber([p["pregunta"] for p in dentro])
    aciertos = dict.fromkeys(busqueda.MODOS, 0)
    reciprocos = dict.fromkeys(busqueda.MODOS, 0.0)
    try:
        with psycopg.connect(config.DATABASE_URL, connect_timeout=5) as conexion:
            for pregunta, vector in zip(dentro, vectores, strict=True):
                for modo in busqueda.MODOS:
                    resultados = busqueda.buscar(conexion, pregunta["pregunta"], vector, modo)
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
    return 0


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
    comandos.add_parser(
        "evaluar",
        help="mide recall@5 y MRR de eval/preguntas.jsonl con búsqueda por vector, texto e híbrida",
    )
    comandos.add_parser(
        "salud", help="verifica la conexión a Postgres y que pgvector esté disponible"
    )
    comando = parser.parse_args(argv).comando
    if comando == "salud":
        return salud()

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
        return evaluar(fuentes)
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
