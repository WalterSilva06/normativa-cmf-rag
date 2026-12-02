import asyncio
import contextlib
from types import SimpleNamespace as NS

import anthropic
import pytest

from normativa_cmf import config
from normativa_cmf.busqueda import Resultado
from normativa_cmf.respuesta import ErrorRespuesta, responder

URL_NCG = "https://www.cmfchile.cl/normativa/ncg_580_2026.pdf"
URL_CIR = "https://www.cmfchile.cl/normativa/cir_2000_2025.pdf"
RESULTADOS = [
    Resultado(
        7, "NCG 580/2026", "Atención de clientes", 3, "Primero.\n\n  Segundo.  ", URL_NCG, 0.82
    ),
    Resultado(9, "CIR 2000/2025", "Reclamos", 1, "Plazo de diez días.", URL_CIR, 0.61),
]
SIN_FUENTE = {
    "respuesta": [],
    "fuentes": [],
    "sin_fuente": True,
    "uso": {"tokens_entrada": 0, "tokens_salida": 0, "costo_usd": 0.0},
}
FUENTE_CIR = {
    "n": 1,
    "documento_id": 9,
    "norma": "CIR 2000/2025",
    "titulo": "Reclamos",
    "pagina": 1,
    "texto_citado": "Plazo de diez días.",
    "url": f"{URL_CIR}#page=1",
    "imagen": "/paginas/9/1.png",
}


class ClienteFalso:
    """Imita client.messages.stream: entrega un stream grabado (los textos y después el mensaje
    final), o lanza `error` al abrirlo; guarda cada pedido y anota si el stream se cerró."""

    def __init__(self, mensaje, textos=(), error=None):
        self.mensaje = mensaje
        self.textos = textos
        self.error = error
        self.pedidos = []
        self.cerrado = False
        self.messages = NS(stream=self._stream)

    def _stream(self, **pedido):
        self.pedidos.append(pedido)
        return self

    async def __aenter__(self):
        if self.error:
            raise self.error
        return NS(text_stream=self._text_stream(), get_final_message=self._final)

    async def __aexit__(self, *excepcion):
        self.cerrado = True

    async def _text_stream(self):
        for texto in self.textos:
            yield texto

    async def _final(self):
        return self.mensaje


def _eventos(cliente, resultados=RESULTADOS, umbral=0.5, recibidos=None, **opciones):
    """Corre responder hasta el final; `recibidos` junta los eventos aunque termine en error."""
    recibidos = [] if recibidos is None else recibidos

    async def juntar():
        async for evento in responder(
            "¿Qué plazo hay?", resultados, umbral, cliente=cliente, **opciones
        ):
            recibidos.append(evento)
        return recibidos

    return asyncio.run(juntar())


def _fin(cliente, **opciones):
    *_, (tipo, datos) = _eventos(cliente, **opciones)
    assert tipo == "fin"
    return datos


def _mensaje(*textos, stop_reason="end_turn", cache=None):
    return NS(
        content=[NS(type="text", text=t) for t in textos],
        stop_reason=stop_reason,
        usage=NS(input_tokens=5000, output_tokens=800, cache_read_input_tokens=cache),
    )


def test_responder_arma_el_pedido_con_los_fragmentos_numerados():
    cliente = ClienteFalso(_mensaje("x [1]"))
    _eventos(cliente)
    (pedido,) = cliente.pedidos
    assert pedido["model"] == "deepseek-flash"
    assert pedido["max_tokens"] == 8000
    assert pedido["thinking"] == {"type": "disabled"}
    assert "[2]" in pedido["system"]
    assert "no está en las normas cargadas" in pedido["system"]
    assert "sin citar ningún resultado" in pedido["system"]
    assert pedido["messages"] == [
        {
            "role": "user",
            "content": "Resultados de búsqueda:\n\n"
            "[1] NCG 580/2026, pág. 3\nPrimero.\n\n  Segundo.\n\n"
            "[2] CIR 2000/2025, pág. 1\nPlazo de diez días.\n\n"
            "Pregunta: ¿Qué plazo hay?",
        }
    ]


def test_responder_con_thinking_lo_activa():
    cliente = ClienteFalso(_mensaje("x [1]"))
    _eventos(cliente, thinking=True)
    assert cliente.pedidos[0]["thinking"] == {"type": "enabled"}


def test_responder_entrega_los_deltas_en_orden_y_cierra_con_fin():
    cliente = ClienteFalso(_mensaje("El plazo es de diez días."), textos=["El plazo", " es de"])
    eventos = _eventos(cliente)
    assert eventos[:2] == [("delta", {"texto": "El plazo"}), ("delta", {"texto": " es de"})]
    assert [tipo for tipo, _ in eventos] == ["delta", "delta", "fin"]
    assert cliente.cerrado


def test_responder_traduce_las_marcas_a_fuentes_numeradas_por_aparicion():
    mensaje = _mensaje("El plazo es de diez días [2]", " y aplica a los bancos [1][2, 9].\n")
    mensaje.content.insert(0, NS(type="thinking", thinking="pienso [1]"))
    salida = _fin(ClienteFalso(mensaje))
    assert salida["sin_fuente"] is False
    assert salida["respuesta"] == [
        {"texto": "El plazo es de diez días", "citas": [1]},
        {"texto": " y aplica a los bancos", "citas": [2, 1]},
        {"texto": ".\n", "citas": []},
    ]
    assert salida["fuentes"] == [
        FUENTE_CIR,
        {
            "n": 2,
            "documento_id": 7,
            "norma": "NCG 580/2026",
            "titulo": "Atención de clientes",
            "pagina": 3,
            "texto_citado": "Primero.\n\n  Segundo.  ",
            "url": f"{URL_NCG}#page=3",
            "imagen": "/paginas/7/3.png",
        },
    ]


def test_responder_conserva_los_saltos_de_linea_junto_a_las_marcas():
    salida = _fin(ClienteFalso(_mensaje("A [1]\n\nB.\n\n[2] C.")))
    assert salida["respuesta"] == [
        {"texto": "A", "citas": [1]},
        {"texto": "\n\nB.\n\n", "citas": [2]},
        {"texto": " C.", "citas": []},
    ]


def test_responder_descarta_las_marcas_fuera_de_rango():
    salida = _fin(ClienteFalso(_mensaje("Según la Ley [0] y el anexo [3].")))
    assert salida["sin_fuente"] is True
    assert salida["fuentes"] == []
    assert salida["respuesta"] == [
        {"texto": "Según la Ley", "citas": []},
        {"texto": " y el anexo", "citas": []},
        {"texto": ".", "citas": []},
    ]


def test_responder_calcula_el_costo_con_la_entrada_en_cache():
    salida = _fin(ClienteFalso(_mensaje("x [2]", cache=1000)))
    # 5000 x 0,30 + 1000 x 0,006 + 800 x 1,20 por millón.
    assert salida["uso"] == {
        "tokens_entrada": 6000,
        "tokens_salida": 800,
        "costo_usd": pytest.approx(0.002466),
    }
    assert _fin(ClienteFalso(_mensaje("x [2]")))["uso"]["costo_usd"] == pytest.approx(0.00246)


def test_responder_bajo_el_umbral_no_llama_a_deepseek():
    cliente = ClienteFalso(None)
    for resultados, umbral in ((RESULTADOS, 0.83), ([], 0.1)):
        assert _eventos(cliente, resultados, umbral) == [("fin", SIN_FUENTE)]
    assert cliente.pedidos == []


def test_responder_en_el_umbral_llama_a_deepseek():
    cliente = ClienteFalso(_mensaje("x [1]"))
    _eventos(cliente, umbral=0.82)
    assert len(cliente.pedidos) == 1


def test_responder_sin_marcas_es_sin_fuente():
    texto = "No está en las normas cargadas."
    salida = _fin(ClienteFalso(_mensaje(texto)))
    assert salida["sin_fuente"] is True
    assert salida["fuentes"] == []
    assert salida["respuesta"] == [{"texto": texto, "citas": []}]


def test_responder_sin_clave_da_error_controlado(monkeypatch):
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "")
    with pytest.raises(ErrorRespuesta, match="Falta DEEPSEEK_API_KEY"):
        _eventos(None)


@pytest.mark.parametrize(
    ("error", "recibido_al_cerrar"),
    [(None, ["delta"]), (anthropic.APIConnectionError(request=None), [])],
)
def test_responder_cierra_antes_del_fin_el_cliente_que_crea(monkeypatch, error, recibido_al_cerrar):
    cliente = ClienteFalso(_mensaje("x [1]"), textos=["x"], error=error)
    recibidos, cierres = [], []

    async def close():
        cierres.append([tipo for tipo, _ in recibidos])

    cliente.close = close
    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(anthropic, "AsyncAnthropic", lambda **_: cliente)
    with pytest.raises(ErrorRespuesta) if error else contextlib.nullcontext():
        _eventos(None, recibidos=recibidos)
    assert cierres == [recibido_al_cerrar]


@pytest.mark.parametrize(
    ("error", "mensaje"),
    [
        (
            anthropic.APIStatusError(
                "Insufficient Balance",
                response=NS(status_code=402, headers={}, request=None),
                body=None,
            ),
            "DeepSeek respondió HTTP 402: saldo agotado.",
        ),
        (
            anthropic.APIStatusError(
                "Unauthorized", response=NS(status_code=401, headers={}, request=None), body=None
            ),
            "DeepSeek respondió HTTP 401.",
        ),
        (anthropic.APIConnectionError(request=None), "No se pudo conectar con DeepSeek."),
    ],
)
def test_responder_un_error_de_la_api_da_error_controlado(error, mensaje):
    with pytest.raises(ErrorRespuesta) as capturado:
        _eventos(ClienteFalso(None, error=error))
    assert str(capturado.value) == mensaje


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_responder_una_detencion_da_error_controlado_tras_los_deltas(stop_reason):
    recibidos = []
    cliente = ClienteFalso(_mensaje("El plazo", stop_reason=stop_reason), textos=["El plazo"])
    with pytest.raises(ErrorRespuesta, match=f"stop_reason={stop_reason}$"):
        _eventos(cliente, recibidos=recibidos)
    assert recibidos == [("delta", {"texto": "El plazo"})]


def test_responder_cancelado_cierra_el_stream_sin_llegar_al_fin():
    cliente = ClienteFalso(None, textos=["El plazo", " es de"])

    async def primero_y_cancelar():
        eventos = responder("¿Qué plazo hay?", RESULTADOS, 0.5, cliente=cliente)
        primero = await anext(eventos)
        await eventos.aclose()
        return primero

    assert asyncio.run(primero_y_cancelar()) == ("delta", {"texto": "El plazo"})
    assert cliente.cerrado
