"""Búsqueda híbrida. Aquí vive la fusión de rankings; las consultas SQL llegan con la base."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

RRF_K = 60


@dataclass(frozen=True)
class Resultado:
    """Un fragmento recuperado, con lo que la respuesta necesita para citarlo."""

    documento_id: int
    norma: str  # "NCG 580/2026"
    titulo: str
    pagina: int
    texto: str
    url: str  # URL del PDF oficial, sin #page
    similitud: float  # coseno contra la pregunta, para el umbral de sin fuente


def fusionar_rrf(rankings: Iterable[Sequence[int]], k: int = RRF_K, limite: int = 8) -> list[int]:
    """Reciprocal Rank Fusion: cada id suma 1 / (k + rango) por lista en que aparece.

    Los empates quedan en el orden en que cada id apareció por primera vez.
    """
    puntajes: dict[int, float] = {}
    for ranking in rankings:
        for rango, fragmento_id in enumerate(ranking, start=1):
            puntajes[fragmento_id] = puntajes.get(fragmento_id, 0.0) + 1 / (k + rango)
    return sorted(puntajes, key=puntajes.__getitem__, reverse=True)[:limite]
