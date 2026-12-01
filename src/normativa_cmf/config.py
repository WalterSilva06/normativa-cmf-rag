"""Configuración del proyecto, leída de variables de entorno."""

import os

# Sin la variable (o vacía), la base de docker-compose.yml.
DATABASE_URL = (
    os.environ.get("DATABASE_URL") or "postgresql://normativa:normativa@127.0.0.1:5432/normativa"
)
