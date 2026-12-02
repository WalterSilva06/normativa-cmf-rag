"""Ingesta del corpus: manifiesto, descarga, conversión con pdf2md y fragmentación."""

import csv
import hashlib
import http.client
import json
import re
import subprocess
import urllib.request
from dataclasses import dataclass
from pathlib import Path

TIPOS = ("NCG", "CIR", "OFC")
COLUMNAS = ("tipo", "numero", "anio", "titulo", "url", "sha256", "excluir")
# shortcut: cuenta palabras y no tokens de bge-m3. Medido con su tokenizer sobre las 30 normas
# del corpus: 1,43 tokens por palabra en prosa, así que 300 palabras dan una mediana de 437
# tokens con el contexto delante y 40 palabras, unos 57. Las tablas y cifras densas pasan de
# 500 tokens (72 de 558 fragmentos, hasta 1.153); bge-m3 lee hasta 8.192, así que nada se
# trunca. Los fallos de la híbrida en la evaluación son fragmentos de 119 a 462 tokens
# (eval/RESULTADOS.md). Contar tokens si una pregunta cuya respuesta está en un fragmento de más
# de 500 tokens recupera peor.
MAX_PALABRAS = 300
SOLAPAMIENTO_PALABRAS = 40

_SHA256 = re.compile(r"[0-9a-f]{64}")
_ANCLA = re.compile(r"^<!-- page: (\d+) -->[ \t]*$", re.MULTILINE)
_ENCABEZADO = re.compile(r"^(#{1,6})\s+(.*)$")
_IMAGEN = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MARCAS = re.compile(r"[*_`#]")
_PALABRA = re.compile(r"\S+\s*")


class ErrorIngesta(Exception):
    """Falla de una norma del manifiesto, con un mensaje para mostrar tal cual."""


@dataclass(frozen=True)
class Fuente:
    tipo: str
    numero: int
    anio: int
    titulo: str
    url: str
    sha256: str

    @property
    def norma(self) -> str:
        return f"{self.tipo} {self.numero}/{self.anio}"

    @property
    def stem(self) -> str:
        return f"{self.tipo.lower()}_{self.numero}_{self.anio}"


@dataclass(frozen=True)
class Fragmento:
    orden: int
    seccion: str | None
    pagina: int
    texto: str


def leer_manifiesto(ruta: Path) -> list[Fuente]:
    """Las normas del manifiesto, sin las filas que traen un motivo en `excluir`."""
    # utf-8-sig: acepta el BOM con que Excel guarda los CSV.
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        lector = csv.DictReader(archivo)
        faltan = [c for c in COLUMNAS if c not in (lector.fieldnames or [])]
        if faltan:
            raise ValueError(f"{ruta}: faltan las columnas {', '.join(faltan)}")
        fuentes = []
        for fila in lector:
            campo = {c: (fila[c] or "").strip() for c in COLUMNAS}
            if campo["excluir"]:
                continue
            try:
                fuentes.append(_fuente(campo))
            except ValueError as error:
                raise ValueError(f"{ruta}:{lector.line_num}: {error}") from error
    return fuentes


def _fuente(campo: dict[str, str]) -> Fuente:
    tipo = campo["tipo"].upper()
    if tipo not in TIPOS:
        raise ValueError(f"tipo {campo['tipo']!r} no es NCG, CIR ni OFC")
    sha256 = campo["sha256"].lower()
    if sha256 and not _SHA256.fullmatch(sha256):
        raise ValueError(f"sha256 {campo['sha256']!r} no tiene 64 caracteres hexadecimales")
    if not campo["url"]:
        raise ValueError("falta la url")
    return Fuente(
        tipo, int(campo["numero"]), int(campo["anio"]), campo["titulo"], campo["url"], sha256
    )


def descargar(fuente: Fuente, carpeta: Path) -> tuple[Path, str]:
    """Descarga el PDF de la norma si falta y verifica su sha256. Devuelve la ruta y el sha256."""
    destino = carpeta / f"{fuente.stem}.pdf"
    if destino.exists():
        sha256 = hashlib.sha256(destino.read_bytes()).hexdigest()
        if sha256 == fuente.sha256 or not fuente.sha256:
            return destino, sha256
    try:
        pedido = urllib.request.Request(fuente.url, headers={"User-Agent": "normativa-cmf-rag"})
        with urllib.request.urlopen(pedido, timeout=60) as respuesta:
            datos = respuesta.read()
    # ValueError: URL sin esquema; HTTPException: descarga cortada a medias.
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise ErrorIngesta(f"{fuente.norma}: no se pudo descargar {fuente.url}: {error}") from error
    sha256 = hashlib.sha256(datos).hexdigest()
    if fuente.sha256 and sha256 != fuente.sha256:
        raise ErrorIngesta(
            f"{fuente.norma}: el sha256 de {fuente.url} no coincide con el manifiesto "
            f"(esperado {fuente.sha256}, descargado {sha256}). La CMF pudo reemplazar el "
            "archivo: revísalo y actualiza el manifiesto."
        )
    carpeta.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(destino.name + ".part")
    parcial.write_bytes(datos)
    parcial.replace(destino)
    return destino, sha256


def convertir(pdf: Path, carpeta_md: Path) -> float:
    """Convierte el PDF con `pdf2md convert --audit`. Devuelve la cobertura de la auditoría."""
    if not pdf.exists():
        raise ErrorIngesta(f"{pdf}: no existe; corre antes `descargar`")
    auditoria = carpeta_md / pdf.stem / "audit.json"
    auditoria.unlink(missing_ok=True)  # que una auditoría vieja no pase por la de esta corrida
    try:
        proceso = subprocess.run(
            ["pdf2md", "convert", str(pdf), "-o", str(carpeta_md), "--audit"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as error:
        raise ErrorIngesta(
            f"{pdf.name}: no se pudo correr pdf2md ({error}); revisa que esté instalado y en "
            "el PATH"
        ) from error
    if not auditoria.exists():
        raise ErrorIngesta(
            f"{pdf.name}: pdf2md terminó con código {proceso.returncode} sin escribir la "
            f"auditoría:\n{(proceso.stderr or proceso.stdout).strip()}"
        )
    try:
        return float(json.loads(auditoria.read_text(encoding="utf-8"))["totals"]["coverage"])
    except (ValueError, KeyError, TypeError) as error:
        raise ErrorIngesta(
            f"{pdf.name}: no se pudo leer la cobertura de {auditoria}: {error!r}"
        ) from error


def fragmentar(
    markdown: str,
    max_palabras: int = MAX_PALABRAS,
    solapamiento: int = SOLAPAMIENTO_PALABRAS,
) -> list[Fragmento]:
    """Parte la salida de pdf2md en fragmentos de una sola página y una sola sección.

    Corta en cada ancla `<!-- page: N -->` y en cada encabezado Markdown; un bloque más largo
    que `max_palabras` se parte en ventanas que se solapan dentro del mismo bloque.
    """
    if not 0 <= solapamiento < max_palabras:
        raise ValueError("el solapamiento debe ser menor que el tamaño máximo")
    partes = _ANCLA.split(_IMAGEN.sub("", _sin_front_matter(markdown.replace("\r\n", "\n"))))
    if partes[0].strip():
        raise ValueError("hay texto antes de la primera ancla <!-- page: N --> de pdf2md")
    fragmentos: list[Fragmento] = []
    ruta: list[tuple[int, str]] = []  # (nivel, título) de los encabezados abiertos
    for numero, contenido in zip(partes[1::2], partes[2::2], strict=True):
        pagina = int(numero)
        lineas: list[str] = []
        for linea in contenido.split("\n"):
            encabezado = _ENCABEZADO.match(linea)
            titulo = _MARCAS.sub("", encabezado[2]).strip() if encabezado else ""
            if not titulo:
                lineas.append(linea)
                continue
            _agregar(fragmentos, "\n".join(lineas), ruta, pagina, max_palabras, solapamiento)
            nivel = len(encabezado[1])
            ruta = [(n, t) for n, t in ruta if n < nivel] + [(nivel, titulo)]
            lineas = []
        _agregar(fragmentos, "\n".join(lineas), ruta, pagina, max_palabras, solapamiento)
    return fragmentos


def texto_para_embedding(norma: str, fragmento: Fragmento) -> str:
    """El fragmento con su contexto delante (`NCG 580/2026 › Sección II`), para el embedding."""
    contexto = " › ".join(filter(None, (norma, fragmento.seccion)))
    return f"{contexto}\n\n{fragmento.texto}"


def _sin_front_matter(texto: str) -> str:
    if texto.startswith("---\n"):
        fin = texto.find("\n---\n", 4)
        if fin != -1:
            return texto[fin + 5 :]
    return texto


def _agregar(
    fragmentos: list[Fragmento],
    texto: str,
    ruta: list[tuple[int, str]],
    pagina: int,
    max_palabras: int,
    solapamiento: int,
) -> None:
    palabras = _PALABRA.findall(texto)
    seccion = " › ".join(t for _, t in ruta) or None
    inicio = 0
    while inicio < len(palabras):
        fin = min(inicio + max_palabras, len(palabras))
        texto_ventana = "".join(palabras[inicio:fin]).strip()
        fragmentos.append(Fragmento(len(fragmentos), seccion, pagina, texto_ventana))
        if fin == len(palabras):
            break
        inicio = fin - solapamiento
