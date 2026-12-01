import importlib

from normativa_cmf import config

# La URL por omisión apunta a la base de docker-compose.yml, publicada solo en 127.0.0.1:
# con localhost, Windows prueba primero ::1 y espera el connect_timeout.
POR_OMISION = "postgresql://normativa:normativa@127.0.0.1:5432/normativa"


def test_database_url_por_omision(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert importlib.reload(config).DATABASE_URL == POR_OMISION


def test_database_url_vacia_usa_la_por_omision(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    assert importlib.reload(config).DATABASE_URL == POR_OMISION


def test_database_url_de_entorno(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://otra@db:5432/otra")
    assert importlib.reload(config).DATABASE_URL == "postgresql://otra@db:5432/otra"
    monkeypatch.delenv("DATABASE_URL")
    importlib.reload(config)
