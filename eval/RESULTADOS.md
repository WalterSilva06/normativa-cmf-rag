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
