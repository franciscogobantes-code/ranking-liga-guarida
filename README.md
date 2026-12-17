# Ranking Liga Weekly · La Guarida del Dragón

Ranking mensual de la Liga Weekly de Star Wars Unlimited de [La Guarida del Dragón](https://www.laguaridadeldragon.cl/), con los resultados de [melee.gg](https://melee.gg/Hub/Organization/16078).

## Puntaje

- 3 puntos por cada victoria (los byes cuentan como victoria).
- 1 punto por asistir a cada weekly.
- Empates en puntos se ordenan por cantidad de victorias.
- Solo cuentan los torneos cuyo nombre dice "Liga Weekly".
- Cada weekly se asigna al mes en que se jugó, en hora de Chile.

## Cómo se actualiza

El flujo `.github/workflows/actualizar.yml` corre los miércoles a las 22:00 (hora de Chile) y repite la descarga algunas veces durante la noche y el jueves, porque GitHub a veces atrasa las tareas programadas:

1. `scraper/scrape.py` descarga los torneos desde melee.gg y escribe `site/data.json`.
2. El cambio se guarda en el repositorio.
3. La carpeta `site/` se publica en GitHub Pages.

Para actualizar a mano: pestaña **Actions** → **Actualizar ranking** → **Run workflow**.

### Botón "Actualizar desde Melee"

Está oculto para los visitantes. Para verlo en tu navegador, abre la página una vez con `?admin` al final:
`https://franciscogobantes-code.github.io/ranking-liga-guarida/?admin`
(para ocultarlo de nuevo: `?admin=0`). El botón abre la pestaña Actions; ahí se pulsa **Run workflow** y la página se recarga sola cuando llegan los datos nuevos.

### Torneos extra que cuentan para la liga

`scraper/incluir.json` lista torneos que suman puntos aunque su nombre no diga "Liga Weekly". Cada entrada es `{"id": 123456}` (ID de Melee) o `{"contiene": "showdown", "fecha": "AAAA-MM-DD"}` (texto del nombre y día en que se jugó, hora de Chile).

### Jugadores que cambian de nombre

Melee no entrega un identificador permanente del jugador, así que si alguien se cambia el nombre, agrega el nombre antiguo en `"alias"` dentro de `scraper/incluir.json`: `"alias": {"nombre_antiguo": "nombre_nuevo"}`. Sus puntos se juntan bajo el nombre nuevo.

## Ranking de Star Wars Legion

La misma página tiene una pestaña **Legion** (link directo: `https://franciscogobantes-code.github.io/ranking-liga-guarida/?juego=legion`).

- Fuente: [historial de Longshanks](https://www.longshanks.org/events/history/?date_from=2025-12-10&evname=La+guarida), solo eventos cuyo nombre dice "Circuito".
- Mismo puntaje: 3 puntos por victoria y 1 por asistir.
- `scraper/scrape_legion.py` usa Playwright (Longshanks arma la tabla con JavaScript) y escribe `site/legion.json`. Corre en el mismo flujo de los miércoles; si falla, el ranking de Unlimited se publica igual.
- `scraper/incluir_legion.json`: `"excluir": [39032]` para sacar un evento por su ID de Longshanks, y `"alias"` para unir nombres. Normalmente no hace falta: Longshanks da un ID fijo por jugador y se muestra su nombre más reciente.

### Pre-liga

Los weeklies anteriores a la liga (noviembre 2025 a marzo 2026) se listan por ID en `"preliga"` dentro de `scraper/incluir.json`. Se muestran como una temporada aparte ("Pre-liga 2025-26") con el mismo puntaje, sin sumar a la Temporada 2026.

### Torneos Oficiales FFG

La pestaña lista los Planetary y Showdown de La Guarida (sin los Showdown jugados como fecha de liga, y solo los que tienen decklist), con el campeón (puesto 1 de las standings finales) y el líder y la base de su decklist en Melee. Los datos quedan en `site/torneos.json`.
