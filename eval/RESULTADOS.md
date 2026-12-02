# Resultados de la evaluación

## Recuperación

Medida el 2026-12-02 con `python -m normativa_cmf evaluar` sobre `eval/preguntas.jsonl`, contra el índice de las 30 normas del corpus: 558 fragmentos de hasta 300 palabras, con embeddings de `BAAI/bge-m3`. Las preguntas se escribieron antes de medir y no se ajustaron después: 26 con la norma y las páginas donde está la respuesta, y 5 fuera de alcance, que no entran en estas métricas.

Un acierto es un fragmento de la norma esperada en una de sus páginas esperadas. recall@5 es la fracción de preguntas con un acierto entre los 5 primeros resultados; MRR, el promedio de 1 / rango del primer acierto entre los 8 que recibe la respuesta, con 0 si no hay.

| Búsqueda | recall@5 | MRR (top 8) |
|---|---|---|
| vector | 0,81 | 0,60 |
| texto | 0,77 | 0,57 |
| hibrida | 0,85 | 0,65 |

### Configuración elegida

Búsqueda híbrida: los 30 fragmentos más cercanos por coseno y los 30 mejores por `ts_rank`, fusionados con RRF (k = 60), de los que pasan 8 a la respuesta. Gana en las dos métricas: deja la respuesta entre los 5 primeros en 22 de 26 preguntas, contra 21 por vector y 20 por texto completo, y es la que más arriba la deja.

El texto completo une los términos de la pregunta con OR. `websearch_to_tsquery` los une con AND, y así ninguna pregunta completa calza entera con un fragmento: con AND, el texto completo mide 0,00 en recall@5 y en MRR, y la híbrida queda igual que vector (0,81 y 0,60).

### Fallos de la híbrida

Fuera de los 8 resultados quedan:

- NCG 462/2021, pág. 2: la periodicidad del archivo de portabilidad financiera.
- NCG 539/2025, págs. 5, 13 y 15: los avisos por pérdida o robo y las causales ante el juzgado de policía local, descritos dentro de las tablas de campos de un archivo.
- NCG 575/2026, pág. 1: sale antes la NCG 539/2025, la norma que modifica.

Ninguno viene del largo de los fragmentos, que se cortan por palabras y no por tokens (el `shortcut` de `ingesta.py`). Medidos con el tokenizer de bge-m3 sobre el texto que se embebe, los fragmentos de esas páginas tienen de 119 a 462 tokens, y la mediana del corpus es 399,5. De los 72 fragmentos de más de 500 tokens, solo uno está en las páginas esperadas de una pregunta (NCG 484/2022, pág. 1, de 501 tokens), y esa pregunta acierta en el rango 2.

## Umbral de sin fuente

Medido el 2026-12-02 con `python -m normativa_cmf evaluar`, con la similitud coseno máxima entre la pregunta y los 8 fragmentos de la búsqueda híbrida.

| Preguntas | Similitud máxima |
|---|---|
| Con norma (26) | de 0,45 a 0,75 |
| Fuera de alcance (5) | de 0,45 a 0,57 |

Los dos grupos se superponen: la pregunta con norma de menor similitud (0,4498, sobre los dineros de cuentas y depósitos que caducan) queda por debajo de las 5 fuera de alcance. Ningún umbral separa los grupos, así que se elige el que no deja sin fuente ninguna pregunta con norma: **0,44**, la mayor similitud con dos decimales bajo esa pregunta. Con él, el umbral no deja sin fuente ninguna de las 5 fuera de alcance: rechazarlas queda a cargo de DeepSeek, que no encuentra en los fragmentos con qué citar. Un umbral de 0,53 dejaría sin fuente 3 de las 5, pero también esa pregunta con norma.

## Respuesta

Pendiente: `python -m normativa_cmf evaluar --respuestas` necesita `DEEPSEEK_API_KEY`. Mide, sobre las mismas preguntas, la cita correcta (la respuesta cita la norma esperada, sobre las 26 con norma), el rechazo correcto (sin fuente, sobre las 5 fuera de alcance) y el costo con el precio de horario punta, con `thinking` desactivado y activado.
