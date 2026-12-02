import json
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from normativa_cmf import config, embeddings, indice
from normativa_cmf.ingesta import ErrorIngesta, Fuente

ESQUEMA = Path(__file__).parents[1] / "sql" / "esquema.sql"
FUENTE = Fuente("NCG", 580, 2026, "Atención de clientes", "https://x/ncg_580_2026.pdf", "")
MD = "<!-- page: 1 -->\n# Crédito\nEl plazo del crédito es de diez días.\n<!-- page: 2 -->\nOtra.\n"


@pytest.fixture
def conexion(monkeypatch):
    """El Postgres de DATABASE_URL en un esquema propio que se descarta al terminar."""
    try:
        conexion = psycopg.connect(config.DATABASE_URL, connect_timeout=2)
    except psycopg.OperationalError as error:
        pytest.skip(f"sin Postgres en DATABASE_URL: {error}")
    monkeypatch.setattr(embeddings, "embeber", lambda textos: [[1.0] + [0.0] * 1023] * len(textos))
    monkeypatch.setattr(
        embeddings, "contar_tokens", lambda textos: [len(t.split()) for t in textos]
    )
    with conexion, conexion.transaction(force_rollback=True):
        conexion.execute("create schema prueba_indice")
        conexion.execute("set local search_path to prueba_indice, public")
        indice.aplicar_esquema(conexion, ESQUEMA)
        yield conexion


def _norma(raiz: Path, pdf: bytes = b"%PDF-1.7 prueba", md: str = MD) -> Path:
    """Escribe el PDF y la conversión de FUENTE bajo raiz; devuelve la ruta del PDF."""
    carpeta = raiz / "md" / FUENTE.stem
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / f"{FUENTE.stem}.md").write_text(md, encoding="utf-8")
    (carpeta / "audit.json").write_text(
        json.dumps({"totals": {"pages": 2, "coverage": 0.995}}), encoding="utf-8"
    )
    ruta = raiz / f"{FUENTE.stem}.pdf"
    ruta.write_bytes(pdf)
    return ruta


def _cuenta(conexion) -> tuple[int, int]:
    return conexion.execute(
        "select (select count(*) from documentos), (select count(*) from fragmentos)"
    ).fetchone()


def test_indexar_dos_veces_no_duplica(conexion, tmp_path):
    pdf = _norma(tmp_path)
    assert indice.indexar(conexion, FUENTE, pdf, tmp_path / "md") == (
        "NCG 580/2026: 2 fragmentos, el más largo de 12 tokens"
    )
    indice.aplicar_esquema(conexion, ESQUEMA)
    assert indice.indexar(conexion, FUENTE, pdf, tmp_path / "md") == "NCG 580/2026: sin cambios"
    assert _cuenta(conexion) == (1, 2)
    assert conexion.execute("select paginas, cobertura, titulo from documentos").fetchone() == (
        2,
        Decimal("0.995"),
        "Atención de clientes",
    )
    assert conexion.execute(
        "select orden, seccion, pagina from fragmentos order by orden"
    ).fetchall() == [(0, "Crédito", 1), (1, "Crédito", 2)]
    # es_unaccent: la consulta sin tilde encuentra el texto con tilde.
    assert conexion.execute(
        "select count(*) from fragmentos where tsv @@ to_tsquery('es_unaccent', 'credito')"
    ).fetchone() == (2,)


def test_indexar_reemplaza_la_norma_si_cambia_el_pdf(conexion, tmp_path):
    indice.indexar(conexion, FUENTE, _norma(tmp_path), tmp_path / "md")
    pdf = _norma(tmp_path, b"%PDF-1.7 nueva version", "<!-- page: 1 -->\nTexto nuevo.\n")
    assert indice.indexar(conexion, FUENTE, pdf, tmp_path / "md") == (
        "NCG 580/2026: 1 fragmentos, el más largo de 4 tokens"
    )
    assert _cuenta(conexion) == (1, 1)
    assert conexion.execute("select texto from fragmentos").fetchone() == ("Texto nuevo.",)


@pytest.mark.parametrize(
    ("borrar", "md", "mensaje"),
    [
        ("pdf", MD, "corre antes `descargar`"),
        ("audit.json", MD, "corre antes `convertir`"),
        ("", "sin anclas", "ancla"),
        ("", "<!-- page: 1 -->\n![](images/a.png)\n", "no tiene texto"),
    ],
)
def test_indexar_informa_la_norma_que_falla(conexion, tmp_path, borrar, md, mensaje):
    pdf = _norma(tmp_path, md=md)
    if borrar == "pdf":
        pdf.unlink()
    elif borrar:
        (tmp_path / "md" / FUENTE.stem / borrar).unlink()
    with pytest.raises(ErrorIngesta, match=f"^NCG 580/2026: .*{mensaje}"):
        indice.indexar(conexion, FUENTE, pdf, tmp_path / "md")
    assert _cuenta(conexion) == (0, 0)
