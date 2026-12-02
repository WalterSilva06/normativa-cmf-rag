import json

import psycopg
import pytest
from fastapi.testclient import TestClient

from normativa_cmf import api, busqueda, embeddings, respuesta
from normativa_cmf.busqueda import Resultado

RESULTADOS = [Resultado(7, "NCG 580/2026", "T", 3, "Plazo.", "https://x/a.pdf", 0.8)]
FIN = {"respuesta": [], "fuentes": [], "sin_fuente": True, "uso": {"costo_usd": 0.0}}

cliente = TestClient(api.app)


class _SinCerrar:
    """Entrega la conexión del fixture sin cerrarla al salir del `with` de la API."""

    def __init__(self, conexion):
        self.conexion = conexion

    def __enter__(self):
        return self.conexion

    def __exit__(self, *_):
        return False


def _sin_postgres():
    raise psycopg.OperationalError("connection refused")


def _eventos(cuerpo):
    """Los (evento, datos) de un cuerpo SSE."""
    eventos = []
    for bloque in cuerpo.strip().split("\n\n"):
        evento, datos = bloque.split("\n")
        eventos.append((evento.removeprefix("event: "), json.loads(datos.removeprefix("data: "))))
    return eventos


@pytest.fixture
def busqueda_falsa(monkeypatch):
    """La búsqueda sin bge-m3 ni Postgres; anota con qué pregunta y umbral se llamó a
    responder."""
    llamadas = []
    monkeypatch.setattr(embeddings, "embeber", lambda textos: [[0.0]] * len(textos))
    monkeypatch.setattr(api, "_conectar", lambda: _SinCerrar(None))
    monkeypatch.setattr(busqueda, "buscar", lambda conexion, pregunta, vector: RESULTADOS)

    def responder_con(*eventos, error=None):
        async def responder(pregunta, resultados, umbral):
            llamadas.append((pregunta, resultados, umbral))
            for evento in eventos:
                yield evento
            if error:
                raise error

        monkeypatch.setattr(respuesta, "responder", responder)

    return responder_con, llamadas


@pytest.mark.parametrize(
    "cuerpo", [{}, {"pregunta": ""}, {"pregunta": "  ab  "}, {"pregunta": "x" * 501}]
)
def test_preguntar_valida_la_entrada_antes_del_stream(busqueda_falsa, cuerpo):
    responder_con, llamadas = busqueda_falsa
    responder_con(("fin", FIN))
    assert cliente.post("/preguntar", json=cuerpo).status_code == 422
    assert llamadas == []


def test_preguntar_emite_los_deltas_y_el_fin_en_sse(busqueda_falsa):
    responder_con, llamadas = busqueda_falsa
    responder_con(("delta", {"texto": "El plazo"}), ("delta", {"texto": " es"}), ("fin", FIN))
    salida = cliente.post("/preguntar", json={"pregunta": "  ¿Qué plazo hay?  "})
    assert salida.status_code == 200
    assert salida.headers["content-type"].startswith("text/event-stream")
    assert _eventos(salida.text) == [
        ("delta", {"texto": "El plazo"}),
        ("delta", {"texto": " es"}),
        ("fin", FIN),
    ]
    assert llamadas == [("¿Qué plazo hay?", RESULTADOS, respuesta.UMBRAL)]


def test_preguntar_un_error_de_la_respuesta_es_un_evento_error(busqueda_falsa):
    responder_con, _ = busqueda_falsa
    error = respuesta.ErrorRespuesta("DeepSeek respondió HTTP 402: saldo agotado.")
    responder_con(("delta", {"texto": "El plazo"}), error=error)
    salida = cliente.post("/preguntar", json={"pregunta": "¿Qué plazo hay?"})
    assert salida.status_code == 200
    assert _eventos(salida.text) == [
        ("delta", {"texto": "El plazo"}),
        ("error", {"mensaje": "DeepSeek respondió HTTP 402: saldo agotado."}),
    ]


def test_preguntar_sin_postgres_da_503_antes_del_stream(busqueda_falsa, monkeypatch):
    monkeypatch.setattr(api, "_conectar", _sin_postgres)
    salida = cliente.post("/preguntar", json={"pregunta": "¿Qué plazo hay?"})
    assert salida.status_code == 503
    assert "connection refused" in salida.json()["detail"]


@pytest.mark.parametrize("ruta", ["/documentos", "/paginas/1/1.png"])
def test_sin_postgres_da_503(monkeypatch, ruta):
    monkeypatch.setattr(api, "_conectar", _sin_postgres)
    assert cliente.get(ruta).status_code == 503


def test_salud_sin_postgres(monkeypatch):
    monkeypatch.setattr(api, "_conectar", _sin_postgres)
    salida = cliente.get("/salud")
    assert salida.status_code == 503
    assert salida.json() == {"base": False, "modelo": False, "documentos": None}


@pytest.fixture
def base(conexion, monkeypatch, tmp_path):
    """El Postgres del fixture conexion con una norma de 2 páginas y la imagen de la página 2."""
    monkeypatch.setattr(api, "_conectar", lambda: _SinCerrar(conexion))
    monkeypatch.setattr(api, "CARPETA_MD", tmp_path)
    (id_,) = conexion.execute(
        "insert into documentos (tipo, numero, anio, titulo, url, sha256, paginas)"
        " values ('NCG', 580, 2026, 'Atención', 'https://x/a.pdf', %s, 2) returning id",
        ("a" * 64,),
    ).fetchone()
    paginas = tmp_path / "ncg_580_2026" / "pages"
    paginas.mkdir(parents=True)
    (paginas / "page_0002.png").write_bytes(b"\x89PNG prueba")
    return id_


def test_documentos(base):
    assert cliente.get("/documentos").json() == [
        {
            "id": base,
            "tipo": "NCG",
            "numero": 580,
            "anio": 2026,
            "titulo": "Atención",
            "url": "https://x/a.pdf",
            "paginas": 2,
        }
    ]


def test_paginas_entrega_el_png_de_la_norma(base):
    salida = cliente.get(f"/paginas/{base}/2.png")
    assert salida.status_code == 200
    assert salida.headers["content-type"] == "image/png"
    assert salida.content == b"\x89PNG prueba"
    for ruta in (f"/paginas/{base}/1.png", f"/paginas/{base + 1}/2.png", f"/paginas/{base}/0.png"):
        assert cliente.get(ruta).status_code == 404


def test_salud_con_base(base):
    salida = cliente.get("/salud")
    assert salida.status_code == 200
    assert salida.json() == {"base": True, "modelo": False, "documentos": 1}


def test_estaticos_con_fallback_a_index(monkeypatch, tmp_path):
    build = tmp_path / "browser"
    build.mkdir()
    (build / "index.html").write_text("<app-root>", encoding="utf-8")
    (build / "main.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secreto.txt").write_text("secreto", encoding="utf-8")
    monkeypatch.setattr(api, "ESTATICOS", build)
    assert cliente.get("/main.js").text == "console.log(1)"
    for ruta in ("/", "/normas/12/3", "/historial", "/..%2Fsecreto.txt"):
        salida = cliente.get(ruta)
        assert salida.status_code == 200
        assert salida.text == "<app-root>"


def test_estaticos_sin_build_da_404(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "ESTATICOS", tmp_path / "sin_build")
    assert cliente.get("/normas").status_code == 404
