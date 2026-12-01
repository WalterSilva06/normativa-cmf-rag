"""CLI del proyecto: python -m normativa_cmf <comando>."""

import argparse
import sys
from pathlib import Path

from normativa_cmf import ingesta

MANIFIESTO = Path("fuentes/fuentes.csv")
CARPETA_PDF = Path("data/pdf")
CARPETA_MD = Path("data/md")
COBERTURA_MINIMA = 0.99


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m normativa_cmf", description=__doc__)
    comandos = parser.add_subparsers(dest="comando", required=True)
    comandos.add_parser(
        "descargar", help="descarga a data/pdf/ los PDF del manifiesto y verifica su sha256"
    )
    comandos.add_parser(
        "convertir", help="convierte con pdf2md --audit los PDF de data/pdf/ a data/md/"
    )
    comando = parser.parse_args(argv).comando

    try:
        fuentes = ingesta.leer_manifiesto(MANIFIESTO)
    except (OSError, ValueError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1
    if not fuentes:
        print(f"{MANIFIESTO} no tiene normas por procesar.")
        return 0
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
