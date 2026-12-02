from pathlib import Path

import psycopg
import pytest

from normativa_cmf import config, embeddings, indice

ESQUEMA = Path(__file__).parents[1] / "sql" / "esquema.sql"


@pytest.fixture
def conexion(monkeypatch):
    """El Postgres de DATABASE_URL en un esquema propio que se descarta al terminar."""
    try:
        conexion = psycopg.connect(config.DATABASE_URL, connect_timeout=2)
    except psycopg.OperationalError as error:
        pytest.skip(f"sin Postgres en DATABASE_URL: {error}")
    monkeypatch.setattr(embeddings, "embeber", lambda textos: [[1.0] + [0.0] * 1023] * len(textos))
    monkeypatch.setattr(
        embeddings, "contar_tokens", lambda textos: [len(t.split()) for t in textos]
    )
    with conexion, conexion.transaction(force_rollback=True):
        conexion.execute("create schema prueba_indice")
        conexion.execute("set local search_path to prueba_indice, public")
        indice.aplicar_esquema(conexion, ESQUEMA)
        yield conexion
