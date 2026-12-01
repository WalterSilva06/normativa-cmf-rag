"""Embeddings con BAAI/bge-m3 detrás de una función. Requiere el grupo de dependencias `modelo`."""

from functools import cache

MODELO = "BAAI/bge-m3"
DIMENSIONES = 1024


@cache
def _modelo():
    # Import perezoso: sentence-transformers y torch solo vienen con `uv sync --group modelo`.
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODELO, device="cpu")


def embeber(textos: list[str]) -> list[list[float]]:
    """Un vector normalizado de DIMENSIONES por texto, listo para la distancia coseno."""
    return _modelo().encode(textos, normalize_embeddings=True).tolist()
