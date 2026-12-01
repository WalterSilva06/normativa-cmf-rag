import hashlib
import http.client
import json
import subprocess

import pytest

from normativa_cmf import ingesta
from normativa_cmf.ingesta import ErrorIngesta, Fragmento, Fuente

ENCABEZADO = "tipo,numero,anio,titulo,url,sha256,excluir\n"
PDF = b"%PDF-1.7 prueba"
SHA_PDF = hashlib.sha256(PDF).hexdigest()


def _fuente(url: str, sha256: str = "") -> Fuente:
    return Fuente("NCG", 580, 2026, "Atención de clientes", url, sha256)


def test_leer_manifiesto_salta_excluidas_y_normaliza(tmp_path):
    ruta = tmp_path / "fuentes.csv"
    ruta.write_text(
        ENCABEZADO
        + f"ncg,580,2026, Atención de clientes ,https://x/ncg_580_2026.pdf,{'A' * 64},\n"
        + "CIR,2000,2025,Escaneada,https://x/cir.pdf,,PDF escaneado sin texto\n",
        encoding="utf-8",
    )
    fuentes = ingesta.leer_manifiesto(ruta)
    assert fuentes == [
        Fuente("NCG", 580, 2026, "Atención de clientes", "https://x/ncg_580_2026.pdf", "a" * 64)
    ]
    assert fuentes[0].norma == "NCG 580/2026"
    assert fuentes[0].stem == "ncg_580_2026"


@pytest.mark.parametrize(
    ("fila", "error"),
    [
        ("XYZ,1,2026,T,https://x/a.pdf,,", ":2: tipo"),
        ("NCG,uno,2026,T,https://x/a.pdf,,", ":2: .*uno"),
        ("NCG,1,2026,T,https://x/a.pdf,abc,", ":2: sha256"),
        ("NCG,1,2026,T,,,", ":2: falta la url"),
    ],
)
def test_leer_manifiesto_rechaza_filas_invalidas(tmp_path, fila, error):
    ruta = tmp_path / "fuentes.csv"
    ruta.write_text(ENCABEZADO + fila + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        ingesta.leer_manifiesto(ruta)


def test_leer_manifiesto_acepta_bom_de_excel(tmp_path):
    ruta = tmp_path / "fuentes.csv"
    ruta.write_text(ENCABEZADO + "NCG,580,2026,T,https://x/a.pdf,,\n", encoding="utf-8-sig")
    assert [f.norma for f in ingesta.leer_manifiesto(ruta)] == ["NCG 580/2026"]


def test_leer_manifiesto_exige_las_columnas(tmp_path):
    ruta = tmp_path / "fuentes.csv"
    ruta.write_text("tipo,numero,anio,titulo,url\n", encoding="utf-8")
    with pytest.raises(ValueError, match="sha256, excluir"):
        ingesta.leer_manifiesto(ruta)


def test_descargar_verifica_sha256_y_no_repite(tmp_path):
    origen = tmp_path / "origen.pdf"
    origen.write_bytes(PDF)
    fuente = _fuente(origen.as_uri(), SHA_PDF)
    ruta, sha256 = ingesta.descargar(fuente, tmp_path / "pdf")
    assert ruta == tmp_path / "pdf" / "ncg_580_2026.pdf"
    assert ruta.read_bytes() == PDF
    assert sha256 == SHA_PDF
    origen.unlink()  # ya descargado: no vuelve a pedir la URL
    assert ingesta.descargar(fuente, tmp_path / "pdf") == (ruta, SHA_PDF)


def test_descargar_sin_sha256_en_el_manifiesto_devuelve_el_hash(tmp_path):
    origen = tmp_path / "origen.pdf"
    origen.write_bytes(PDF)
    _, sha256 = ingesta.descargar(_fuente(origen.as_uri()), tmp_path / "pdf")
    assert sha256 == SHA_PDF


def test_descargar_reemplaza_un_archivo_que_no_coincide(tmp_path):
    origen = tmp_path / "origen.pdf"
    origen.write_bytes(PDF)
    viejo = tmp_path / "pdf" / "ncg_580_2026.pdf"
    viejo.parent.mkdir()
    viejo.write_bytes(b"otro contenido")
    ingesta.descargar(_fuente(origen.as_uri(), SHA_PDF), tmp_path / "pdf")
    assert viejo.read_bytes() == PDF


def test_descargar_falla_si_el_sha256_no_coincide(tmp_path):
    origen = tmp_path / "origen.pdf"
    origen.write_bytes(PDF)
    with pytest.raises(ErrorIngesta, match="no coincide con el manifiesto"):
        ingesta.descargar(_fuente(origen.as_uri(), "0" * 64), tmp_path / "pdf")
    assert not (tmp_path / "pdf").exists()


def test_descargar_url_que_no_responde(tmp_path):
    with pytest.raises(ErrorIngesta, match="no se pudo descargar"):
        ingesta.descargar(_fuente((tmp_path / "no-existe.pdf").as_uri()), tmp_path / "pdf")


def test_descargar_cortada_a_medias(tmp_path, monkeypatch):
    class Cortada:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            raise http.client.IncompleteRead(b"%PDF", 100)

    monkeypatch.setattr(ingesta.urllib.request, "urlopen", lambda *a, **k: Cortada())
    with pytest.raises(ErrorIngesta, match="no se pudo descargar"):
        ingesta.descargar(_fuente("https://x/a.pdf"), tmp_path / "pdf")
    assert not (tmp_path / "pdf").exists()


@pytest.fixture
def pdf(tmp_path):
    ruta = tmp_path / "pdf" / "ncg_580_2026.pdf"
    ruta.parent.mkdir()
    ruta.write_bytes(PDF)
    return ruta


def test_convertir_corre_pdf2md_y_lee_la_cobertura(tmp_path, pdf, monkeypatch):
    md = tmp_path / "md"
    auditoria = md / "ncg_580_2026" / "audit.json"
    llamadas = []

    def falso(comando, **kwargs):
        llamadas.append(comando)
        auditoria.parent.mkdir(parents=True)
        auditoria.write_text(json.dumps({"totals": {"coverage": 0.995}}))
        return subprocess.CompletedProcess(comando, 0, "", "")

    monkeypatch.setattr(ingesta.subprocess, "run", falso)
    assert ingesta.convertir(pdf, md) == 0.995
    assert llamadas == [["pdf2md", "convert", str(pdf), "-o", str(md), "--audit"]]


def test_convertir_no_lee_una_auditoria_vieja(tmp_path, pdf, monkeypatch):
    vieja = tmp_path / "md" / "ncg_580_2026" / "audit.json"
    vieja.parent.mkdir(parents=True)
    vieja.write_text(json.dumps({"totals": {"coverage": 1.0}}))
    monkeypatch.setattr(
        ingesta.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 2, "", "falló")
    )
    with pytest.raises(ErrorIngesta, match="código 2 sin escribir la auditoría:\nfalló"):
        ingesta.convertir(pdf, tmp_path / "md")


@pytest.mark.parametrize("contenido", ["{no es json", '{"totals": {}}'])
def test_convertir_con_auditoria_ilegible(tmp_path, pdf, monkeypatch, contenido):
    auditoria = tmp_path / "md" / "ncg_580_2026" / "audit.json"

    def falso(comando, **kwargs):
        auditoria.parent.mkdir(parents=True)
        auditoria.write_text(contenido)
        return subprocess.CompletedProcess(comando, 0, "", "")

    monkeypatch.setattr(ingesta.subprocess, "run", falso)
    with pytest.raises(ErrorIngesta, match="no se pudo leer la cobertura"):
        ingesta.convertir(pdf, tmp_path / "md")


def test_convertir_sin_pdf2md(tmp_path, pdf, monkeypatch):
    def falso(comando, **kwargs):
        raise FileNotFoundError(comando[0])

    monkeypatch.setattr(ingesta.subprocess, "run", falso)
    with pytest.raises(ErrorIngesta, match="no se pudo correr pdf2md"):
        ingesta.convertir(pdf, tmp_path / "md")


def test_convertir_sin_pdf_descargado(tmp_path):
    with pytest.raises(ErrorIngesta, match="corre antes `descargar`"):
        ingesta.convertir(tmp_path / "ncg_1_2026.pdf", tmp_path / "md")


MARKDOWN = """---
source: "ncg_580_2026.pdf"
pages: 2
---

<!-- page: 1 -->

# Norma de Carácter General N° 580

## **I. Ámbito**

Texto del ámbito.

![](images/ncg_580_2026-0-0.png)

## II. Reclamos

Primer párrafo de reclamos.

<!-- page: 2 -->

Sigue la sección de reclamos.

### Numeral 3

Plazo de respuesta.
"""

FRAGMENTOS = [
    Fragmento(0, "Norma de Carácter General N° 580 › I. Ámbito", 1, "Texto del ámbito."),
    Fragmento(
        1, "Norma de Carácter General N° 580 › II. Reclamos", 1, "Primer párrafo de reclamos."
    ),
    Fragmento(
        2, "Norma de Carácter General N° 580 › II. Reclamos", 2, "Sigue la sección de reclamos."
    ),
    Fragmento(
        3, "Norma de Carácter General N° 580 › II. Reclamos › Numeral 3", 2, "Plazo de respuesta."
    ),
]


def test_fragmentar_parte_por_pagina_y_por_seccion():
    assert ingesta.fragmentar(MARKDOWN) == FRAGMENTOS


def test_fragmentar_acepta_fin_de_linea_de_windows():
    assert ingesta.fragmentar(MARKDOWN.replace("\n", "\r\n")) == FRAGMENTOS


def test_fragmentar_respeta_el_tamano_y_solapa_dentro_de_la_pagina():
    palabras = [f"p{i}" for i in range(25)]
    md = "<!-- page: 1 -->\n" + " ".join(palabras) + "\n<!-- page: 2 -->\notra página\n"
    fragmentos = ingesta.fragmentar(md, max_palabras=10, solapamiento=3)
    assert [f.texto.split() for f in fragmentos] == [
        palabras[0:10],
        palabras[7:17],
        palabras[14:24],
        palabras[21:25],
        ["otra", "página"],
    ]
    assert [f.pagina for f in fragmentos] == [1, 1, 1, 1, 2]
    assert [f.orden for f in fragmentos] == [0, 1, 2, 3, 4]


def test_fragmentar_sin_texto_no_da_fragmentos():
    assert ingesta.fragmentar("<!-- page: 1 -->\n\n![](images/a.png)\n") == []


@pytest.mark.parametrize("md", ["texto suelto\n<!-- page: 1 -->\nx", "sin anclas de página"])
def test_fragmentar_exige_las_anclas_de_pdf2md(md):
    with pytest.raises(ValueError, match="ancla"):
        ingesta.fragmentar(md)


def test_fragmentar_valida_el_solapamiento():
    with pytest.raises(ValueError, match="solapamiento"):
        ingesta.fragmentar("<!-- page: 1 -->\nx", max_palabras=10, solapamiento=10)


def test_texto_para_embedding_antepone_norma_y_seccion():
    assert (
        ingesta.texto_para_embedding("NCG 580/2026", Fragmento(0, "II. Reclamos", 3, "Plazo."))
        == "NCG 580/2026 › II. Reclamos\n\nPlazo."
    )
    assert ingesta.texto_para_embedding("NCG 580/2026", Fragmento(0, None, 1, "x")) == (
        "NCG 580/2026\n\nx"
    )
