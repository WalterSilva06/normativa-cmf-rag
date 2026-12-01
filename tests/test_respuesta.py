import asyncio
from types import SimpleNamespace as NS

import pytest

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


class ClienteFalso:
    """Imita client.beta.messages.stream: entrega un stream grabado (los textos y después el
    mensaje final), guarda cada pedido y anota si el stream se cerró."""

    def __init__(self, mensaje, textos=()):
        self.mensaje = mensaje
        self.textos = textos
        self.pedidos = []
        self.cerrado = False
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **pedido):
        self.pedidos.append(pedido)
        return self

    async def __aenter__(self):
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


def _cita(indice, inicio, fin, texto):
    return NS(
        type="search_result_location",
        search_result_index=indice,
        start_block_index=inicio,
        end_block_index=fin,
        cited_text=texto,
    )


def _mensaje(content, stop_reason="end_turn", stop_details=None):
    return NS(
        content=content,
        stop_reason=stop_reason,
        stop_details=stop_details,
        usage=NS(input_tokens=5000, output_tokens=800),
    )


def test_responder_arma_el_pedido_con_un_search_result_por_fragmento():
    cliente = ClienteFalso(_mensaje([NS(type="text", text="x", citations=[_cita(0, 0, 1, "P")])]))
    _eventos(cliente, effort="medium")
    (pedido,) = cliente.pedidos
    assert pedido["model"] == "claude-opus-5-5"
    assert pedido["max_tokens"] == 16000
    assert pedido["output_config"] == {"effort": "medium"}
    assert pedido["betas"] == ["server-side-fallback-2026-07-01"]
    assert pedido["fallbacks"] == "default"
    assert "no está en las normas cargadas" in pedido["system"]
    (mensaje,) = pedido["messages"]
    assert mensaje["role"] == "user"
    assert mensaje["content"] == [
        {
            "type": "search_result",
            "source": f"{URL_NCG}#page=3",
            "title": "NCG 580/2026, pág. 3",
            "content": [{"type": "text", "text": "Primero."}, {"type": "text", "text": "Segundo."}],
            "citations": {"enabled": True},
        },
        {
            "type": "search_result",
            "source": f"{URL_CIR}#page=1",
            "title": "CIR 2000/2025, pág. 1",
            "content": [{"type": "text", "text": "Plazo de diez días."}],
            "citations": {"enabled": True},
        },
        {"type": "text", "text": "¿Qué plazo hay?"},
    ]


def test_responder_entrega_los_deltas_en_orden_y_cierra_con_fin():
    mensaje = _mensaje([NS(type="text", text="El plazo es de diez días.", citations=None)])
    cliente = ClienteFalso(mensaje, textos=["El plazo", " es de", " diez días."])
    eventos = _eventos(cliente)
    assert eventos[:3] == [
        ("delta", {"texto": "El plazo"}),
        ("delta", {"texto": " es de"}),
        ("delta", {"texto": " diez días."}),
    ]
    assert [tipo for tipo, _ in eventos] == ["delta", "delta", "delta", "fin"]
    assert cliente.cerrado


def test_responder_traduce_las_citas_a_fuentes_numeradas():
    cliente = ClienteFalso(
        _mensaje(
            [
                NS(type="thinking", thinking=""),
                NS(
                    type="text",
                    text="El plazo es de diez días",
                    citations=[_cita(1, 0, 1, "Plazo")],
                ),
                NS(
                    type="text",
                    text=" y aplica a los bancos.",
                    citations=[_cita(0, 1, 2, "Segundo."), _cita(1, 0, 1, "Plazo")],
                ),
                NS(type="text", text="\n", citations=None),
            ]
        )
    )
    salida = _fin(cliente)
    assert salida["sin_fuente"] is False
    assert salida["respuesta"] == [
        {"texto": "El plazo es de diez días", "citas": [1]},
        {"texto": " y aplica a los bancos.", "citas": [2, 1]},
        {"texto": "\n", "citas": []},
    ]
    assert salida["fuentes"] == [
        {
            "n": 1,
            "documento_id": 9,
            "norma": "CIR 2000/2025",
            "titulo": "Reclamos",
            "pagina": 1,
            "texto_citado": "Plazo",
            "url": f"{URL_CIR}#page=1",
            "imagen": "/paginas/9/1.png",
        },
        {
            "n": 2,
            "documento_id": 7,
            "norma": "NCG 580/2026",
            "titulo": "Atención de clientes",
            "pagina": 3,
            "texto_citado": "Segundo.",
            "url": f"{URL_NCG}#page=3",
            "imagen": "/paginas/7/3.png",
        },
    ]
    assert salida["uso"] == {
        "tokens_entrada": 5000,
        "tokens_salida": 800,
        "costo_usd": pytest.approx(0.036),
    }


def test_responder_bajo_el_umbral_no_llama_a_claude():
    cliente = ClienteFalso(None)
    for resultados, umbral in ((RESULTADOS, 0.83), ([], 0.1)):
        assert _eventos(cliente, resultados, umbral) == [("fin", SIN_FUENTE)]
    assert cliente.pedidos == []


def test_responder_en_el_umbral_llama_a_claude():
    cliente = ClienteFalso(_mensaje([NS(type="text", text="x", citations=[_cita(0, 0, 1, "P")])]))
    _eventos(cliente, umbral=0.82)
    assert len(cliente.pedidos) == 1


def test_responder_sin_citas_es_sin_fuente():
    texto = "No está en las normas cargadas."
    cliente = ClienteFalso(_mensaje([NS(type="text", text=texto, citations=None)]))
    salida = _fin(cliente)
    assert salida["sin_fuente"] is True
    assert salida["fuentes"] == []
    assert salida["respuesta"] == [{"texto": texto, "citas": []}]


def test_responder_un_rechazo_final_da_error_controlado_tras_los_deltas():
    mensaje = _mensaje([], stop_reason="refusal", stop_details=NS(category="cyber"))
    recibidos = []
    with pytest.raises(ErrorRespuesta, match="stop_reason=refusal \\(categoría cyber\\)"):
        _eventos(ClienteFalso(mensaje, textos=["El plazo"]), recibidos=recibidos)
    assert recibidos == [("delta", {"texto": "El plazo"})]


def test_responder_una_respuesta_cortada_da_error_controlado():
    mensaje = _mensaje([NS(type="text", text="El plazo", citations=None)], "max_tokens")
    with pytest.raises(ErrorRespuesta, match="stop_reason=max_tokens$"):
        _eventos(ClienteFalso(mensaje))


def test_responder_cancelado_cierra_el_stream_sin_llegar_al_fin():
    cliente = ClienteFalso(None, textos=["El plazo", " es de"])

    async def primero_y_cancelar():
        eventos = responder("¿Qué plazo hay?", RESULTADOS, 0.5, cliente=cliente)
        primero = await anext(eventos)
        await eventos.aclose()
        return primero

    assert asyncio.run(primero_y_cancelar()) == ("delta", {"texto": "El plazo"})
    assert cliente.cerrado
