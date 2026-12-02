import math

import pytest

from normativa_cmf.busqueda import buscar, fusionar_rrf


def test_rrf_suma_los_rangos_de_ambas_listas():
    # 1: 1/61 + 1/62; 3: 1/63 + 1/61; 2: 1/62
    assert fusionar_rrf([[1, 2, 3], [3, 1]]) == [1, 3, 2]


def test_rrf_empate_conserva_el_orden_de_aparicion():
    assert fusionar_rrf([[1, 2], [2, 1]]) == [1, 2]
    assert fusionar_rrf([[2, 1], [1, 2]]) == [2, 1]


def test_rrf_id_en_una_sola_lista():
    # 1 y 3 empatan con 1/61 cada uno; 2 queda con 1/62
    assert fusionar_rrf([[1, 2], [3]]) == [1, 3, 2]


def test_rrf_listas_vacias():
    assert fusionar_rrf([[], []]) == []
    assert fusionar_rrf([]) == []


def test_rrf_corta_en_el_limite():
    assert fusionar_rrf([list(range(20))]) == list(range(8))
    assert fusionar_rrf([list(range(20))], limite=3) == [0, 1, 2]


# Vectores de 1024 con el coseno contra la pregunta fijado: 1, 0,6 y 0.
PREGUNTA_VECTOR = [1.0] + [0.0] * 1023
FRAGMENTOS = [
    ("Otra materia sin relación.", 1, PREGUNTA_VECTOR),
    ("El plazo para responder un reclamo es de diez días hábiles.", 2, [0.0, 1.0] + [0.0] * 1022),
    ("Las comisiones del crédito.", 3, [0.6, 0.8] + [0.0] * 1022),
]


@pytest.fixture
def corpus(conexion):
    documento_id = conexion.execute(
        "insert into documentos (tipo, numero, anio, titulo, url, sha256, paginas)"
        " values ('NCG', 580, 2026, 'Atención de clientes', 'https://x/a.pdf', %s, 3)"
        " returning id",
        ("0" * 64,),
    ).fetchone()[0]
    for orden, (texto, pagina, vector) in enumerate(FRAGMENTOS):
        conexion.execute(
            "insert into fragmentos (documento_id, orden, pagina, texto, embedding)"
            " values (%s, %s, %s, %s, %s::vector)",
            (documento_id, orden, pagina, texto, str(vector)),
        )
    return conexion, documento_id


def test_buscar_ordena_por_cada_modo(corpus):
    conexion, _ = corpus
    # Sin tildes y con palabras que el fragmento no tiene: el texto completo une términos con OR.
    pregunta = "¿Cual es el plazo de respuesta de un reclamo?"

    def paginas(modo, **kwargs):
        return [r.pagina for r in buscar(conexion, pregunta, PREGUNTA_VECTOR, modo, **kwargs)]

    assert paginas("vector") == [1, 3, 2]
    assert paginas("texto") == [2]
    # RRF: la página 2 suma 1/63 + 1/61; la 1 y la 3 quedan con 1/61 y 1/62.
    assert paginas("hibrida") == [2, 1, 3]
    assert paginas("hibrida", limite=1) == [2]
    assert paginas("vector", limite=2) == [1, 3]


def test_buscar_trae_lo_que_la_respuesta_cita(corpus):
    conexion, documento_id = corpus
    resultados = buscar(conexion, "plazo de un reclamo", PREGUNTA_VECTOR)
    primero = resultados[0]
    assert (primero.documento_id, primero.norma, primero.titulo, primero.pagina, primero.url) == (
        documento_id,
        "NCG 580/2026",
        "Atención de clientes",
        2,
        "https://x/a.pdf",
    )
    assert primero.texto == FRAGMENTOS[1][0]
    similitudes = {r.pagina: r.similitud for r in resultados}
    assert all(
        math.isclose(similitudes[p], s, abs_tol=1e-6) for p, s in [(1, 1.0), (2, 0.0), (3, 0.6)]
    )


def test_buscar_sin_coincidencias_de_texto(corpus):
    conexion, _ = corpus
    assert buscar(conexion, "de la el", PREGUNTA_VECTOR, "texto") == []
    assert [r.pagina for r in buscar(conexion, "de la el", PREGUNTA_VECTOR)] == [1, 3, 2]
