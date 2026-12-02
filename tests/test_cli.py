import hashlib
import json
import subprocess
from pathlib import Path

import psycopg
import pytest

from normativa_cmf import indice, ingesta
from normativa_cmf.__main__ import main

PDF = b"%PDF-1.7 prueba"
SHA_PDF = hashlib.sha256(PDF).hexdigest()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Un repo vacío como directorio de trabajo, con el manifiesto que pasa cada test."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "fuentes").mkdir()

    def manifiesto(*filas):
        (tmp_path / "fuentes" / "fuentes.csv").write_text(
            "tipo,numero,anio,titulo,url,sha256,excluir\n" + "".join(f + "\n" for f in filas),
            encoding="utf-8",
        )

    return tmp_path, manifiesto


def test_manifiesto_sin_normas(repo, capsys):
    _, manifiesto = repo
    manifiesto()
    assert main(["descargar"]) == 0
    assert "no tiene normas por procesar" in capsys.readouterr().out


def test_manifiesto_invalido(repo, capsys):
    _, manifiesto = repo
    manifiesto("XYZ,1,2026,T,https://x/a.pdf,,")
    assert main(["descargar"]) == 1
    assert "tipo 'XYZ'" in capsys.readouterr().err


def test_descargar(repo, capsys):
    raiz, manifiesto = repo
    origen = raiz / "origen.pdf"
    origen.write_bytes(PDF)
    manifiesto(f"NCG,580,2026,T,{origen.as_uri()},,", f"CIR,1,2025,T,{origen.as_uri()},{SHA_PDF},")
    assert main(["descargar"]) == 0
    salida = capsys.readouterr().out
    assert f"NCG 580/2026: sin sha256 en el manifiesto; agrega {SHA_PDF}" in salida
    assert "CIR 1/2025: ok" in salida
    assert (raiz / "data" / "pdf" / "ncg_580_2026.pdf").read_bytes() == PDF


def test_descargar_sigue_tras_un_error_y_sale_con_1(repo, capsys):
    raiz, manifiesto = repo
    origen = raiz / "origen.pdf"
    origen.write_bytes(PDF)
    manifiesto(f"NCG,580,2026,T,{origen.as_uri()},{'0' * 64},", f"CIR,1,2025,T,{origen.as_uri()},,")
    assert main(["descargar"]) == 1
    salida = capsys.readouterr()
    assert "ERROR NCG 580/2026: el sha256" in salida.err
    assert "CIR 1/2025: sin sha256" in salida.out


def test_descargar_url_sin_esquema_sigue_con_la_norma_siguiente(repo, capsys):
    raiz, manifiesto = repo
    origen = raiz / "origen.pdf"
    origen.write_bytes(PDF)
    manifiesto("NCG,1,2026,T,www.cmfchile.cl/a.pdf,,", f"CIR,1,2025,T,{origen.as_uri()},,")
    assert main(["descargar"]) == 1
    salida = capsys.readouterr()
    assert "ERROR NCG 1/2026: no se pudo descargar www.cmfchile.cl/a.pdf" in salida.err
    assert "CIR 1/2025: sin sha256" in salida.out


@pytest.fixture
def pdfs(repo):
    raiz, manifiesto = repo
    manifiesto("NCG,580,2026,T,https://x/a.pdf,,", "CIR,1,2025,T,https://x/b.pdf,,")
    carpeta = raiz / "data" / "pdf"
    carpeta.mkdir(parents=True)
    for stem in ("ncg_580_2026", "cir_1_2025"):
        (carpeta / f"{stem}.pdf").write_bytes(PDF)


def test_convertir_informa_la_cobertura_y_marca_la_baja(pdfs, monkeypatch, capsys):
    coberturas = {"ncg_580_2026": 0.995, "cir_1_2025": 0.9}

    def falso(comando, **kwargs):
        pdf, carpeta_md = Path(comando[2]), Path(comando[4])
        auditoria = carpeta_md / pdf.stem / "audit.json"
        auditoria.parent.mkdir(parents=True, exist_ok=True)
        auditoria.write_text(json.dumps({"totals": {"coverage": coberturas[pdf.stem]}}))
        return subprocess.CompletedProcess(comando, 0, "", "")

    monkeypatch.setattr(ingesta.subprocess, "run", falso)
    assert main(["convertir"]) == 1
    salida = capsys.readouterr().out
    assert "NCG 580/2026: cobertura 99.50%\n" in salida
    assert "CIR 1/2025: cobertura 90.00% (bajo el mínimo 99%" in salida


def test_convertir_sin_pdf2md_sigue_con_la_norma_siguiente(pdfs, monkeypatch, capsys):
    def falso(comando, **kwargs):
        raise FileNotFoundError(comando[0])

    monkeypatch.setattr(ingesta.subprocess, "run", falso)
    assert main(["convertir"]) == 1
    errores = capsys.readouterr().err
    assert errores.count("no se pudo correr pdf2md") == 2
    assert "ncg_580_2026.pdf" in errores and "cir_1_2025.pdf" in errores


class _Conexion:
    """Conexión falsa de psycopg: cada consulta devuelve la fila siguiente."""

    def __init__(self, *filas):
        self.filas = iter(filas)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, _consulta):
        return self

    def fetchone(self):
        return next(self.filas)


# El fixture repo no trae manifiesto: salud no lo lee.
def test_salud(repo, monkeypatch, capsys):
    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: _Conexion(("17.6",), ("0.8.1",)))
    assert main(["salud"]) == 0
    assert "Postgres 17.6 con pgvector 0.8.1 disponible: ok" in capsys.readouterr().out


def test_salud_sin_pgvector(repo, monkeypatch, capsys):
    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: _Conexion(("17.6",), None))
    assert main(["salud"]) == 1
    assert "no tiene pgvector" in capsys.readouterr().err


def test_salud_sin_conexion(repo, monkeypatch, capsys):
    def rechazar(*_, **__):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(psycopg, "connect", rechazar)
    assert main(["salud"]) == 1
    assert "ERROR Postgres: connection refused" in capsys.readouterr().err


def test_indexar_sin_conexion(repo, monkeypatch, capsys):
    _, manifiesto = repo
    manifiesto("NCG,580,2026,T,https://x/a.pdf,,")

    def rechazar(*_, **__):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(psycopg, "connect", rechazar)
    assert main(["indexar"]) == 1
    assert "ERROR Postgres: connection refused" in capsys.readouterr().err


def test_indexar_sin_esquema(repo, monkeypatch, capsys):
    _, manifiesto = repo
    manifiesto("NCG,580,2026,T,https://x/a.pdf,,")
    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: _Conexion())
    assert main(["indexar"]) == 1
    assert "esquema.sql" in capsys.readouterr().err


def test_indexar_sigue_con_la_norma_siguiente(repo, monkeypatch, capsys):
    _, manifiesto = repo
    manifiesto("NCG,580,2026,T,https://x/a.pdf,,", "CIR,1,2025,T,https://x/b.pdf,,")
    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: _Conexion())
    esquemas = []
    monkeypatch.setattr(indice, "aplicar_esquema", lambda _conexion, ruta: esquemas.append(ruta))

    def indexar(_conexion, fuente, pdf, carpeta_md):
        if fuente.tipo == "NCG":
            raise ingesta.ErrorIngesta(f"{fuente.norma}: falla")
        return f"{fuente.norma}: {pdf} {carpeta_md}"

    monkeypatch.setattr(indice, "indexar", indexar)
    assert main(["indexar"]) == 1
    salida = capsys.readouterr()
    assert esquemas == [Path("sql/esquema.sql")]
    assert "ERROR NCG 580/2026: falla" in salida.err
    assert f"CIR 1/2025: {Path('data/pdf/cir_1_2025.pdf')} {Path('data/md')}" in salida.out
