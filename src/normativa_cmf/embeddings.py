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


def cargado() -> bool:
    """Si bge-m3 ya está en memoria: la primera llamada a embeber lo carga."""
    return _modelo.cache_info().currsize > 0


def contar_tokens(textos: list[str]) -> list[int]:
    """Los tokens de bge-m3 de cada texto, con los especiales: lo que el modelo lee de cada uno."""
    return [len(ids) for ids in _modelo().tokenizer(textos)["input_ids"]]
