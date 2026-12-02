import hashlib
import json
import subprocess
from pathlib import Path

import psycopg
import pytest

from normativa_cmf import busqueda, config, embeddings, indice, ingesta, respuesta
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


def _resultado(norma, pagina, similitud=0.5):
    return busqueda.Resultado(1, norma, "T", pagina, "texto", "https://x/a.pdf", similitud)


def _preguntas(raiz, *preguntas):
    (raiz / "eval").mkdir()
    (raiz / "eval" / "preguntas.jsonl").write_text(
        "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in preguntas), encoding="utf-8"
    )


def test_evaluar_mide_recall_y_mrr_por_modo(repo, monkeypatch, capsys):
    raiz, manifiesto = repo
    manifiesto("NCG,580,2026,T,https://x/a.pdf,,", "CIR,1,2025,T,https://x/b.pdf,,")
    _preguntas(
        raiz,
        {"pregunta": "uno", "norma": "NCG 580/2026", "paginas": [3]},
        {"pregunta": "dos", "norma": "NCG 580/2026", "paginas": [5, 6]},
        {"pregunta": "fuera", "norma": None, "paginas": []},
    )
    otra = _resultado("CIR 1/2025", 3)  # la página esperada, pero de otra norma
    acierto = {"uno": _resultado("NCG 580/2026", 3), "dos": _resultado("NCG 580/2026", 6)}
    # El rango del acierto en cada modo; None, que no aparece.
    rangos = {
        ("uno", "vector"): 2,
        ("uno", "texto"): None,
        ("uno", "hibrida"): 1,
        ("dos", "vector"): 6,
        ("dos", "texto"): 1,
        ("dos", "hibrida"): 3,
    }
    llamadas = []

    def buscar(conexion, pregunta, vector, modo):
        llamadas.append((pregunta, modo))
        rango = rangos.get((pregunta, modo))
        return [otra] * 8 if rango is None else [otra] * (rango - 1) + [acierto[pregunta]]

    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: _Conexion())
    monkeypatch.setattr(embeddings, "embeber", lambda textos: [[0.0]] * len(textos))
    monkeypatch.setattr(busqueda, "buscar", buscar)
    assert main(["evaluar"]) == 0
    salida = capsys.readouterr().out
    assert "2 preguntas con norma esperada; 1 fuera de alcance" in salida
    # vector: recall 1/2, MRR (1/2 + 1/6) / 2; texto: 1/2 y 1/2; hibrida: 2/2 y (1 + 1/3) / 2.
    assert "| vector | 0,50 | 0,33 |" in salida
    assert "| texto | 0,50 | 0,50 |" in salida
    assert "| hibrida | 1,00 | 0,67 |" in salida
    # La pregunta fuera de alcance solo se busca con la híbrida, para el umbral.
    assert sorted(m for p, m in llamadas if p == "fuera") == ["hibrida"]
    assert len(llamadas) == 7


@pytest.mark.parametrize(
    ("linea", "mensaje"),
    [
        ('{"pregunta": "x", "norma": "NCG 1/2000", "paginas": [1]}', "no está en"),
        ('{"pregunta": "x", "norma": "NCG 580/2026", "paginas": []}', "paginas"),
        ('{"pregunta": "x", "norma": "NCG 580/2026", "paginas": ["3"]}', "paginas"),
        ('{"pregunta": "x", "norma": "NCG 580/2026", "paginas": 3}', "paginas"),
        ('{"pregunta": "x", "norma": "NCG 580/2026", "paginas": true}', "paginas"),
        ('{"pregunta": "", "norma": null, "paginas": []}', "falta el texto"),
        ('{"pregunta": "x", "norma": null}', "KeyError"),
        ("no es json", "JSONDecodeError"),
    ],
)
def test_evaluar_informa_la_linea_que_falla(repo, capsys, linea, mensaje):
    raiz, manifiesto = repo
    manifiesto("NCG,580,2026,T,https://x/a.pdf,,")
    (raiz / "eval").mkdir()
    (raiz / "eval" / "preguntas.jsonl").write_text(
        '{"pregunta": "ok", "norma": null, "paginas": []}\n' + linea + "\n", encoding="utf-8"
    )
    assert main(["evaluar"]) == 1
    error = capsys.readouterr().err
    assert "preguntas.jsonl:2: " in error and mensaje in error


def test_evaluar_sin_archivo_o_sin_preguntas_dentro(repo, capsys):
    raiz, manifiesto = repo
    manifiesto("NCG,580,2026,T,https://x/a.pdf,,")
    assert main(["evaluar"]) == 1
    assert "preguntas.jsonl" in capsys.readouterr().err
    _preguntas(raiz, {"pregunta": "fuera", "norma": None, "paginas": []})
    assert main(["evaluar"]) == 1
    assert "no tiene preguntas con norma esperada" in capsys.readouterr().err


def _evaluar_con(raiz, manifiesto, monkeypatch, similitudes):
    """Prepara evaluar con una pregunta por entrada de `similitudes` ({pregunta: (norma,
    similitud)}): la híbrida devuelve un resultado de esa norma, en la página 1, con esa
    similitud."""
    manifiesto("NCG,580,2026,T,https://x/a.pdf,,")
    _preguntas(
        raiz,
        *(
            {"pregunta": p, "norma": n, "paginas": [1] if n else []}
            for p, (n, _) in similitudes.items()
        ),
    )
    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: _Conexion())
    monkeypatch.setattr(embeddings, "embeber", lambda textos: [[0.0]] * len(textos))

    def buscar(conexion, pregunta, vector, modo):
        norma, similitud = similitudes[pregunta]
        return [_resultado(norma or "NCG 580/2026", 1, similitud)]

    monkeypatch.setattr(busqueda, "buscar", buscar)


def test_evaluar_informa_la_similitud_contra_el_umbral(repo, monkeypatch, capsys):
    raiz, manifiesto = repo
    similitudes = {
        "uno": ("NCG 580/2026", 0.71),
        "dos": ("NCG 580/2026", 0.45),
        "fuera": (None, 0.38),
        "lejos": (None, 0.52),
    }
    _evaluar_con(raiz, manifiesto, monkeypatch, similitudes)
    monkeypatch.setattr(respuesta, "UMBRAL", 0.5)
    assert main(["evaluar"]) == 0
    salida = capsys.readouterr().out
    assert (
        "Similitud máxima de la híbrida: con norma, de 0,45 a 0,71; fuera de alcance, de 0,38 a "
        "0,52.\nUmbral 0,50: deja sin fuente, sin llamar a DeepSeek, 1 de 2 fuera de alcance y "
        "1 de 2 con norma." in salida
    )
    assert "| thinking |" not in salida


def test_evaluar_respuestas_sin_clave_no_busca(repo, monkeypatch, capsys):
    raiz, manifiesto = repo
    _evaluar_con(raiz, manifiesto, monkeypatch, {"uno": ("NCG 580/2026", 0.7)})
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "")
    monkeypatch.setattr(embeddings, "embeber", lambda textos: pytest.fail("embebió"))
    assert main(["evaluar", "--respuestas"]) == 1
    assert "necesita DEEPSEEK_API_KEY" in capsys.readouterr().err


def test_evaluar_respuestas_mide_citas_rechazos_y_costo(repo, monkeypatch, capsys):
    raiz, manifiesto = repo
    similitudes = {
        "cita": ("NCG 580/2026", 0.7),
        "otra": ("NCG 580/2026", 0.7),
        "falla": ("NCG 580/2026", 0.7),
        "fuera": (None, 0.3),
    }
    _evaluar_con(raiz, manifiesto, monkeypatch, similitudes)
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "k")
    pedidos = []

    async def responder(pregunta, resultados, umbral, thinking):
        pedidos.append((pregunta, thinking))
        if pregunta == "falla" and thinking:
            raise respuesta.ErrorRespuesta("DeepSeek respondió HTTP 402: saldo agotado.")
        yield "delta", {"texto": "x"}
        # Con thinking, "otra" cita la norma esperada; sin thinking, otra norma.
        norma = "CIR 1/2025" if pregunta == "otra" and not thinking else "NCG 580/2026"
        fuentes = [] if pregunta == "fuera" else [{"norma": norma}]
        costo = 0.004 if thinking else 0.002
        uso = {"tokens_entrada": 1, "tokens_salida": 1, "costo_usd": costo}
        yield "fin", {"fuentes": fuentes, "sin_fuente": not fuentes, "uso": uso}

    monkeypatch.setattr(respuesta, "responder", responder)
    assert main(["evaluar", "--respuestas"]) == 0
    salida = capsys.readouterr()
    # Sin thinking: 2 de 3 citan la norma, 4 preguntas a 0,002. Con thinking: 2 de 3 (falla da
    # error), 3 preguntas a 0,004 entre 4.
    assert "| desactivado | 0,67 | 1 de 1 | 0 | 0,0080 | 0,0020 |" in salida.out
    assert "| activado | 0,67 | 1 de 1 | 1 | 0,0120 | 0,0030 |" in salida.out
    assert "ERROR 'falla': DeepSeek respondió HTTP 402: saldo agotado." in salida.err
    assert len(pedidos) == 8


def test_servir_carga_el_modelo_y_levanta_la_api(repo, monkeypatch):
    import uvicorn

    from normativa_cmf.api import app

    embebidos, corridas = [], []
    monkeypatch.setattr(embeddings, "embeber", lambda textos: embebidos.append(textos))
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: corridas.append((args, kwargs)))
    assert main(["servir"]) == 0
    assert len(embebidos) == 1
    assert corridas == [((app,), {"host": "127.0.0.1", "port": 8000})]


def test_servir_sin_el_grupo_modelo(repo, monkeypatch, capsys):
    import uvicorn

    def sin_modelo(textos):
        raise ImportError("No module named 'sentence_transformers'")

    monkeypatch.setattr(embeddings, "embeber", sin_modelo)
    monkeypatch.setattr(uvicorn, "run", lambda *_, **__: pytest.fail("levantó la API"))
    assert main(["servir"]) == 1
    assert "uv sync --group modelo" in capsys.readouterr().err
