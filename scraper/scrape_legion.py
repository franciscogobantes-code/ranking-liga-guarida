#!/usr/bin/env python3
"""Descarga los torneos "Circuito La Guarida del Dragón" de Star Wars Legion desde
longshanks.org y escribe site/legion.json con el mismo formato que site/data.json.

Longshanks arma la tabla de posiciones con JavaScript, así que se usa Playwright
(Chromium sin ventana). Los torneos terminados que ya estén en legion.json se
reutilizan para no volver a pedirlos.
"""
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "https://legion.longshanks.org"
DESDE = "2025-12-10"
BUSQUEDA = "La guarida"
FILTRO = "circuito"
OUT = Path(__file__).resolve().parent.parent / "site" / "legion.json"
INCLUIR = Path(__file__).resolve().parent / "incluir_legion.json"


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def config():
    if INCLUIR.exists():
        return json.loads(INCLUIR.read_text())
    return {}


def goto(page, url, tries=3):
    for i in range(tries):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            return
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
            page.wait_for_timeout(3000)


def cerrar_cookies(page):
    try:
        btn = page.locator("#cookie_permission button, #cookie_permission a").first
        if btn.count():
            btn.click(timeout=2000)
    except Exception:  # noqa: BLE001
        pass


def listar_eventos(page):
    """Eventos del historial de Longshanks cuyo nombre dice "Circuito"."""
    eventos, vistos = [], set()
    pagina, total = 1, 1
    while pagina <= total:
        url = f"{BASE}/events/history/?date_from={DESDE}&evname={BUSQUEDA.replace(' ', '+')}"
        if pagina > 1:
            url += f"&page={pagina}"
        goto(page, url)
        page.wait_for_timeout(1500)
        cerrar_cookies(page)
        if pagina == 1:
            for href in page.eval_on_selector_all("a[href*='page=']", "els => els.map(e => e.getAttribute('href'))"):
                m = re.search(r"page=(\d+)", href or "")
                if m:
                    total = max(total, int(m.group(1)))
        cards = page.eval_on_selector_all(".event_display", """cards => cards.map(c => {
            const a = c.querySelector('.event_name a') || c.querySelector('a[href*="/event/"]');
            let fecha = '';
            const tds = c.querySelectorAll('td');
            for (let i = 0; i < tds.length; i++) {
              const img = tds[i].querySelector('img[alt="Date"]');
              if (img && tds[i+1]) { fecha = tds[i+1].textContent.trim(); break; }
            }
            return {nombre: a ? a.textContent.trim() : '', href: a ? a.getAttribute('href') : '',
                    fecha, texto: c.innerText};
        })""")
        for c in cards:
            m = re.search(r"/event/(\d+)", c["href"] or "")
            es_gt = bool(re.search(r"\bgt\b|grand tournament|championship", norm(c["nombre"])))
            if not m or (FILTRO not in norm(c["nombre"]) and not es_gt):
                continue
            eid = int(m.group(1))
            if eid in vistos:
                continue
            vistos.add(eid)
            f = re.search(r"\d{4}-\d{2}-\d{2}", c["fecha"]) or re.search(r"\d{4}-\d{2}-\d{2}", c["texto"])
            eventos.append({
                "id": eid,
                "name": " ".join(c["nombre"].split()),
                "fecha": f.group(0) if f else None,
                "terminado": "finished" in norm(c["texto"]) or "finalizado" in norm(c["texto"]),
                "gt": es_gt,
            })
        pagina += 1
    return eventos


def leer_ranking(page, eid):
    """[[pid, nombre, victorias, derrotas, empates, puesto], ...] de la pestaña Ranking."""
    for intento in range(3):
        goto(page, f"{BASE}/event/{eid}/?tab=ranking")
        cerrar_cookies(page)
        try:
            page.wait_for_selector(".player[id^='player_']", timeout=25000)
        except Exception:  # noqa: BLE001
            if intento == 2:
                return []
            continue
        page.wait_for_timeout(1000)
        filas = page.eval_on_selector_all(".player[id^='player_']", """rows => rows.map(r => {
            const t = sel => { const e = r.querySelector(sel); return e ? e.textContent.trim() : ''; };
            const rank = r.querySelector('.rank');
            return {id: r.id, cls: r.className, rankCls: rank ? rank.className : '',
                    nombre: t('.player_link') || t('.data'), rank: t('.rank'),
                    w: t('.wins'), l: t('.loss'), d: t('.draws')};
        })""")
        # Las filas "c<id>" son del corte final (top X): sus partidas se suman a las
        # del suizo y el puesto final de esos jugadores es el del corte.
        num = lambda s: int(re.search(r"\d+", s).group(0)) if re.search(r"\d+", s or "") else 0  # noqa: E731
        suizo, corte = {}, {}
        for f in filas:
            if "accordion" in f["cls"] or "opponent" in f["rankCls"]:
                continue
            if not re.search(r"\d", f["w"] or ""):
                continue
            pid = f["id"].replace("player_", "")
            nombre = " ".join(re.sub(r"\s*#\d+\s*$", "", f["nombre"]).split())
            if not nombre or nombre.lower() in ("bye", "drop"):
                continue
            destino = corte if pid.startswith("c") else suizo
            pid = pid.lstrip("c")
            if pid in destino:
                continue
            destino[pid] = [pid, nombre, num(f["w"]), num(f["l"]), num(f["d"]), num(f["rank"]) or len(destino) + 1]
        for pid, c in corte.items():
            if pid in suizo:
                s_ = suizo[pid]
                s_[2] += c[2]; s_[3] += c[3]; s_[4] += c[4]; s_[5] = c[5]
        res = sorted(suizo.values(), key=lambda r: r[5])
        if res:
            return res
    return []


def leer_campeon(page, eid):
    """Facción y lista del 1° lugar (para la pestaña Torneos Oficiales). Se llama con la
    pestaña Ranking ya abierta."""
    info = page.evaluate(r"""() => {
        const rows = [...document.querySelectorAll(".player[id^='player_']")]
          .filter(r => !r.className.includes('accordion'));
        const num = r => parseInt((r.querySelector('.rank')||{}).textContent) || 999;
        // Si hubo corte final (filas c<id>), el campeón es el 1° del corte
        const corte = rows.filter(r => r.id.startsWith('player_c'));
        const pool = corte.length ? corte : rows;
        const w = pool.sort((a,b) => num(a)-num(b))[0];
        if (!w) return null;
        const fac = w.querySelector('.factions img.award, .factions img[title]');
        const lst = w.querySelector('img[onclick^="pop_list("]');
        const m = lst ? lst.getAttribute('onclick').match(/pop_list\((\d+)/) : null;
        return {faction: fac ? fac.getAttribute('title') : null, listId: m ? +m[1] : null};
    }""")
    if not info:
        return None
    if info.get("listId"):
        try:
            texto = page.evaluate("""async (q) => {
                const r = await fetch('/admin/lists/pop_info.php?' + q);
                return await r.text();
            }""", f"id={info['listId']}&event={eid}")
            nombre = re.search(r'"listname":"([^"]*)"', texto)
            if nombre:
                info["list"] = nombre.group(1)
        except Exception as e:  # noqa: BLE001
            print(f"::warning title=Lista Legion::{eid}: {e}")
    return info


def main():
    prev = {}
    if OUT.exists():
        try:
            prev = {x["id"]: x for x in json.loads(OUT.read_text())["tournaments"]}
        except Exception:  # noqa: BLE001
            prev = {}
    cfg = config()
    excluir = set(cfg.get("excluir", []))
    alias = cfg.get("alias", {})

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page(locale="es-CL", user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"))
        eventos = listar_eventos(page)
        print(f"{len(eventos)} eventos 'Circuito' o GT en Longshanks")
        out = []
        for ev in eventos:
            if ev["id"] in excluir:
                print(f"  {ev['id']} {ev['name']}: excluido por incluir_legion.json")
                continue
            old = prev.get(ev["id"])
            # Se reutiliza solo si ya trae el puesto final (sexta columna)
            if (old and old.get("status") == 4 and ev["terminado"] and all(len(r) >= 6 for r in old["res"])
                    and (not ev["gt"] or old.get("campeon"))):
                old["gt"] = ev["gt"]
                out.append(old)
                continue
            filas = leer_ranking(page, ev["id"])
            campeon = None
            if ev["gt"] and filas:
                try:
                    campeon = leer_campeon(page, ev["id"])
                    print(f"    campeón GT: {campeon}")
                except Exception as e:  # noqa: BLE001
                    print(f"::warning title=Campeón GT::{ev['id']}: {e}")
            print(f"  {ev['id']} {ev['name']} ({ev['fecha']}): {len(filas)} jugadores")
            if not filas:
                print(f"::warning title=Legion::Sin tabla de posiciones para {ev['id']} {ev['name']}")
                if old:
                    out.append(old)
                continue
            out.append({
                "id": ev["id"],
                "name": ev["name"],
                # Mediodía en Chile para que el torneo quede en el día correcto
                "date": f"{ev['fecha']}T15:00:00Z" if ev["fecha"] else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": 4 if ev["terminado"] else 1,
                "gt": ev["gt"],  # GT / Championship: puntaje total x1.5
                "res": filas,
                **({"campeon": campeon} if campeon else {}),  # facción y lista del 1° lugar (solo GT)
            })
        browser.close()

    if not out:
        sys.exit("No se encontró ningún torneo; no se sobrescribe legion.json")

    # Longshanks da un ID fijo por jugador: se usa el nombre más reciente de cada ID
    out.sort(key=lambda x: x["date"])
    nombre_actual = {}
    for t in out:
        for pid, nombre, *_ in t["res"]:
            nombre_actual[pid] = alias.get(nombre, nombre)
    payload = {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tournaments": out,  # res: [id_longshanks, nombre_en_ese_torneo, V, D, E, puesto_final]
        "nombres": nombre_actual,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    print(f"Escrito {OUT} con {len(out)} torneos")


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:  # noqa: BLE001
        msg = str(e).replace("\n", " ")[:900]
        print(f"::error title=Scraper Legion::{type(e).__name__}: {msg}")
        raise
