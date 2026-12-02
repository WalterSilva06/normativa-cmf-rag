"""Búsqueda híbrida: vectores y texto completo en Postgres, fusionados por RRF."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import psycopg

RRF_K = 60
CANDIDATOS = 30  # por lista, antes de fusionar
LIMITE = 8  # los fragmentos que recibe la respuesta
MODOS = ("vector", "texto", "hibrida")

# Las CANDIDATOS más cercanas por coseno (con el índice HNSW) y las CANDIDATOS mejores por ts_rank,
# con su rango en cada lista. websearch_to_tsquery une los términos con AND, que en una pregunta
# completa casi nunca calza con un fragmento: se pasan a OR y ts_rank ordena por coincidencias.
_CONSULTA = """
with por_vector as (
  select id, row_number() over (order by distancia, id) as rango
  from (
    select id, embedding <=> %(vector)s::vector as distancia
    from fragmentos
    order by distancia
    limit %(candidatos)s
  ) cercanos
),
consulta as (
  select replace(websearch_to_tsquery('es_unaccent', %(texto)s)::text, ' & ', ' | ')::tsquery as q
),
por_texto as (
  select id, row_number() over (order by puntaje desc, id) as rango
  from (
    select f.id, ts_rank(f.tsv, c.q) as puntaje
    from fragmentos f, consulta c
    where f.tsv @@ c.q
    order by puntaje desc, f.id
    limit %(candidatos)s
  ) coincidentes
)
select f.id, v.rango, t.rango, f.documento_id, d.tipo || ' ' || d.numero || '/' || d.anio,
       d.titulo, f.pagina, f.texto, d.url, 1 - (f.embedding <=> %(vector)s::vector)
from por_vector v
full join por_texto t using (id)
join fragmentos f using (id)
join documentos d on d.id = f.documento_id
"""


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


def buscar(
    conexion: psycopg.Connection,
    pregunta: str,
    vector: Sequence[float],
    modo: str = "hibrida",
    limite: int = LIMITE,
) -> list[Resultado]:
    """Los fragmentos para la pregunta, de mejor a peor, según el modo de MODOS.

    "vector" ordena por coseno contra `vector`, el embedding de la pregunta; "texto", por ts_rank
    de sus palabras; "hibrida" fusiona las dos listas con RRF.
    """
    filas = conexion.execute(
        _CONSULTA, {"vector": str(list(vector)), "texto": pregunta, "candidatos": CANDIDATOS}
    ).fetchall()
    por_vector = [f[0] for f in sorted((f for f in filas if f[1] is not None), key=lambda f: f[1])]
    por_texto = [f[0] for f in sorted((f for f in filas if f[2] is not None), key=lambda f: f[2])]
    ids = {
        "vector": por_vector[:limite],
        "texto": por_texto[:limite],
        "hibrida": fusionar_rrf([por_vector, por_texto], limite=limite),
    }[modo]
    resultados = {f[0]: Resultado(*f[3:]) for f in filas}
    return [resultados[i] for i in ids]


def fusionar_rrf(
    rankings: Iterable[Sequence[int]], k: int = RRF_K, limite: int = LIMITE
) -> list[int]:
    """Reciprocal Rank Fusion: cada id suma 1 / (k + rango) por lista en que aparece.

    Los empates quedan en el orden en que cada id apareció por primera vez.
    """
    puntajes: dict[int, float] = {}
    for ranking in rankings:
        for rango, fragmento_id in enumerate(ranking, start=1):
            puntajes[fragmento_id] = puntajes.get(fragmento_id, 0.0) + 1 / (k + rango)
    return sorted(puntajes, key=puntajes.__getitem__, reverse=True)[:limite]
