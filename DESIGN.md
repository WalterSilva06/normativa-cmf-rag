# Diseño del front (`web/`)

El sistema visual del front: la dirección, los tokens, la tipografía, los componentes y el movimiento. Todo vive en `web/src/styles.css` (estilos globales; los componentes no tienen estilos propios) y en las plantillas de `web/src/app/`.

## Dirección: «Constancia»

Cada respuesta se lee como una constancia: lo afirmado lleva timbre (la cita `[n]`) y foja (la página del PDF oficial); lo que no está en las normas cargadas dice «No consta». El mundo sale del papel de seguridad, el timbre en tinta violeta y las páginas foliadas.

- «Consta» y «No consta» son solo rótulos visuales. Nunca se escribe «certificado» ni «copia fiel», ni se usan sellos o escudos del Estado. El aviso legal del pie se mantiene.
- Fuera: burbujas de chat, degradados, iconos de destellos, glassmorphism y la identidad de la CMF.
- Sin modo oscuro: el papel es parte del sistema. Los colores son tokens, así que una variante oscura solo redefine `:root`.

## Reglas

- Jerarquía por contraste de escala: metadatos (página, tokens, US$, fechas, conteos) en mono pequeña frente al cuerpo serif.
- Números de página y de norma alineados a la derecha, con cifras tabulares.
- El violeta del timbre aparece solo donde se puede actuar: citas, Preguntar, enlaces, filtros y foco.
- Una sola geometría, la del timbre (borde fino, esquinas de 3 px), para la cita, el anillo de foco y los rótulos de estado.
- Colores planos. El guilloche (SVG en línea) aparece en un solo lugar: el borde superior de la foja.

## Color

| Token | Valor | Uso |
|---|---|---|
| `--papel` | `#F3F0E8` | fondo de página |
| `--hoja` | `#FBF9F4` | superficies de lectura: consulta, foja, registros |
| `--tinta` | `#17161C` | texto, filetes del membrete y del resultado |
| `--tinta-suave` | `#55525C` | texto secundario y metadatos |
| `--regla` | `#C9C2B0` | filetes y bordes |
| `--timbre` | `#4C3B8F` | lo accionable |
| `--timbre-suave` | `#E7E2F3` | fondo de la cita elegida y del filtro activo |
| `--resaltado` | `#F4E58A` | el texto citado |
| `--error` | `#9E2A22` | errores |

Contraste medido (WCAG): `--tinta-suave` 6,7:1 sobre `--papel` y 7,3:1 sobre `--hoja`; `--timbre` 7,9:1 sobre `--papel`, 8,6:1 sobre `--hoja` y 7,1:1 sobre `--timbre-suave`; `--error` 6,6:1 sobre `--papel`. `--regla` es solo para filetes: los campos llevan el borde inferior en `--tinta-suave`.

## Tipografía

- **Source Serif 4** (variable, tamaños ópticos, pesos 400–700) para títulos y cuerpo. La respuesta va a 1,1875 rem con una medida de 65 caracteres.
- **IBM Plex Mono** (400 y 500) para metadatos, rótulos, navegación y botones; los rótulos van en mayúsculas con espaciado de 0,06–0,08 em.
- Auto-hospedadas en `web/src/fuentes/` (subset latino `.woff2`, `font-display: swap`) con sus licencias OFL; `styles.css` las carga con `url()` y el build de Angular las empaqueta.

## Componentes

- **Membrete** (`app.ts`): «Normativa CMF» en serif grande, el conteo de normas cargadas en mono a la derecha (de `/documentos`, cacheado en `Api`) y un filete de tinta. Navegación en mono mayúscula con subrayado violeta en la activa. El aviso queda fijo abajo como pie de documento.
- **Cita-timbre** (`.cita`): botón con borde violeta y número en mono. Los corchetes de `[n]` quedan en el DOM (copiar, tests) pero ocultos a la vista. Elegida: `--timbre-suave` y borde doble con `box-shadow`, sin mover el texto.
- **Foja** (`.panel`, `.foja`): guilloche arriba, encabezado en mono «[n] NCG 461 · pág. 12», título en serif, el texto citado con resaltador y la imagen de la página como hoja (filete y sombra mínima).
- **Rótulo de estado** (`.constancia`): mayúsculas mono dentro del contorno doble del timbre. «No consta» junto al aviso sin fuente en Preguntar; «Consta · n fuentes» o «No consta» en el Historial.
- **Registro** (`.lista`): filas con filetes. En Normas: tipo y número en mono (el número a la derecha), título en serif, páginas tabulares y enlace al PDF. En Historial: fecha en mono, pregunta en serif y su rótulo. En móvil las columnas se apilan.
- **Filtro por tipo**: botones Todos / NCG / CIR / OFC con `aria-pressed`.
- **Visor**: la página centrada sobre el papel; anterior, siguiente y PDF en mono. Precarga la página siguiente y pasa de página con ← y → (sin modificadores; `aria-keyshortcuts` en los enlaces).
- **Foco**: anillo de 2 px en `--timbre` en todos los controles.

## Movimiento

Solo feedback, cambios de estado y continuidad. CSS (`@keyframes` y View Transitions), sin dependencias. Entradas con `cubic-bezier(0.16, 1, 0.3, 1)`, salidas más rápidas, sin rebotes. El contenido es visible si una animación no corre.

| Qué | Cómo | Duración |
|---|---|---|
| Cambio de vista | `withViewTransitions()` en `app.config.ts`, fundido cruzado | 150 ms sale, 200 ms entra |
| Cada estado del resultado | fundido | 180 ms |
| Citas al llegar el `fin` | opacidad y escala 0,96 → 1, escalonadas hasta 150 ms | 180 ms |
| Elegir una cita | la foja funde; el resaltado se pinta de izquierda a derecha | 200 + 300 ms |
| Escribiendo | cursor fino fijo al final del texto | — |
| Buscando | línea indeterminada bajo el formulario mientras dura `cargando` | — |
| Botones, filtros y citas | cambio de fondo o borde | 120 ms |
| Página del visor | fundido de la imagen, ya precargada | 150 ms |

Con `prefers-reduced-motion: reduce` no hay escalas, barridos ni view transitions; quedan los cambios de color y opacidad.

## Clases que leen los tests

`.lista .norma`, `.tipos button`, `.paginacion a`, `img.precarga`, `.ejemplo`, `.respuesta` (con `[1]` en el texto), `.secundario`, `.cita`, `mark`, `.panel a[href]`, `.constancia`, `.sin-fuente`, `.conteo` y `[aria-live="polite"]`. Cambiarlas obliga a tocar los `*.spec.ts`.
