"""CLI del proyecto: python -m normativa_cmf <comando>."""

import argparse
import sys
from pathlib import Path

import psycopg

from normativa_cmf import config, indice, ingesta

MANIFIESTO = Path("fuentes/fuentes.csv")
ESQUEMA = Path("sql/esquema.sql")
CARPETA_PDF = Path("data/pdf")
CARPETA_MD = Path("data/md")
COBERTURA_MINIMA = 0.99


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
