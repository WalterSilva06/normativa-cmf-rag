"""Configuración del proyecto, leída de variables de entorno."""

import os

# Sin la variable (o vacía), la base de docker-compose.yml.
DATABASE_URL = (
    os.environ.get("DATABASE_URL") or "postgresql://normativa:normativa@127.0.0.1:5432/normativa"
)
# Sin la variable, la respuesta lanza ErrorRespuesta en vez de llamar a DeepSeek.
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
