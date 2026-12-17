#!/usr/bin/env python3
"""Descarga los torneos "Liga Weekly" de La Guarida del Dragón desde melee.gg
y escribe site/data.json con las victorias/derrotas de cada jugador por torneo.

Solo usa la biblioteca estándar. Los torneos ya terminados que estén en el
data.json anterior se reutilizan para no volver a pedirlos.
"""
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from html.parser import HTMLParser
from pathlib import Path

ORG_ID = 16078
BASE = "https://melee.gg"
FILTRO = "liga weekly"
STATUS_TERMINADO = 4
OUT = Path(__file__).resolve().parent.parent / "site" / "data.json"
INCLUIR = Path(__file__).resolve().parent / "incluir.json"
OUT_DESTACADOS = Path(__file__).resolve().parent.parent / "site" / "torneos.json"
DESTACADOS = ("planetary", "showdown")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36")

STANDING_COLUMNS = [
    ("Rank", True, True), ("Player", False, False), ("Decklists", False, False),
    ("MatchRecord", False, False), ("GameRecord", False, False), ("Points", True, True),
    ("OpponentMatchWinPercentage", False, True), ("TeamGameWinPercentage", False, True),
    ("OpponentGameWinPercentage", False, True), ("FinalTiebreaker", False, True),
    ("OpponentCount", True, True),
]

MATCH_COLUMNS = [
    ("TableNumber", True, True),
    ("PodNumber", True, True),
    ("Teams", False, False),
    ("Decklists", False, False),
    ("ResultString", False, False),
]


def datatables_body(columns, length=500, extra=None):
    p = {"draw": "1", "start": "0", "length": str(length),
         "search[value]": "", "search[regex]": "false",
         "order[0][column]": "0", "order[0][dir]": "asc"}
    for i, (name, searchable, orderable) in enumerate(columns):
        p[f"columns[{i}][data]"] = name
        p[f"columns[{i}][name]"] = name
        p[f"columns[{i}][searchable]"] = str(searchable).lower()
        p[f"columns[{i}][orderable]"] = str(orderable).lower()
        p[f"columns[{i}][search][value]"] = ""
        p[f"columns[{i}][search][regex]"] = "false"
    p.update(extra or {})
    return urllib.parse.urlencode(p).encode()


def request(path, body=None, tries=4):
    url = BASE + path
    headers = {"User-Agent": UA, "Accept": "application/json, text/javascript, text/html, */*; q=0.01",
               "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
               "Origin": BASE, "Referer": f"{BASE}/Hub/Organization/{ORG_ID}"}
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        headers["X-Requested-With"] = "XMLHttpRequest"
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=body, headers=headers,
                                         method="POST" if body is not None else "GET")
            with urllib.request.urlopen(req, timeout=40) as r:
                text = r.read().decode("utf-8")
            time.sleep(0.4)
            return text
        except urllib.error.HTTPError as e:
            if attempt == tries - 1:
                cuerpo = e.read()[:300].decode("utf-8", "replace")
                raise RuntimeError(f"Falló {url}: HTTP {e.code} {dict(e.headers).get('Server','')} | {cuerpo}") from e
            time.sleep(2 * (attempt + 1))
        except Exception as e:  # noqa: BLE001
            if attempt == tries - 1:
                raise RuntimeError(f"Falló {url}: {e}") from e
            time.sleep(2 * (attempt + 1))


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


class RoundIds(HTMLParser):
    """Lee los data-id de los botones de ronda de un bloque (emparejamientos o standings)."""

    def __init__(self, container="pairings-round-selector-container"):
        super().__init__()
        self.container = container
        self.depth = 0
        self.ids = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.depth:
            if tag == "div":
                self.depth += 1
            if "round-selector" in (a.get("class") or "").split() and a.get("data-id"):
                self.ids.append(a["data-id"])
        elif a.get("id") == self.container:
            self.depth = 1

    def handle_endtag(self, tag):
        if self.depth and tag == "div":
            self.depth -= 1


def scrape_tournament(t):
    parser = RoundIds()
    parser.feed(request(f"/Tournament/View/{t['ID']}"))
    rounds = list(dict.fromkeys(parser.ids))
    players = {}
    first_match = None
    body = datatables_body(MATCH_COLUMNS)
    for rid in rounds:
        data = json.loads(request(f"/Match/GetRoundMatches/{rid}", body)).get("data") or []
        for m in data:
            created = m.get("DateCreated")
            if created and (first_match is None or created < first_match):
                first_match = created
            comps = m.get("Competitors") or []
            names = []
            for c in comps:
                ps = (c.get("Team") or {}).get("Players") or []
                u = " / ".join(p.get("Username") or p.get("DisplayName") or "?" for p in ps)
                names.append(u)
                players.setdefault(u, [0, 0, 0])
            if len(comps) == 1:          # bye = victoria
                players[names[0]][0] += 1
                continue
            if len(comps) < 2 or not m.get("HasResult"):
                continue
            a = comps[0].get("GameWinsAndGameByes") or 0
            b = comps[1].get("GameWinsAndGameByes") or 0
            if a > b:
                players[names[0]][0] += 1; players[names[1]][1] += 1
            elif b > a:
                players[names[1]][0] += 1; players[names[0]][1] += 1
            else:
                players[names[0]][2] += 1; players[names[1]][2] += 1
    return {
        "id": t["ID"],
        "name": " ".join((t.get("Name") or "").split()),
        # La fecha del primer emparejamiento es más confiable que la fecha
        # declarada del torneo (algunos torneos tienen mal la fecha en Melee).
        "date": first_match or t.get("StartDate"),
        "status": t.get("Status"),
        "res": [[u, w, l, d] for u, (w, l, d) in players.items()],
    }


class Decklist(HTMLParser):
    """Lee las cartas por categoría de una página /Decklist/View/<id>."""

    def __init__(self):
        super().__init__()
        self.cat = None
        self.en = None   # "title" | "card"
        self.buf = ""
        self.cards = {}

    def handle_starttag(self, tag, attrs):
        cls = (dict(attrs).get("class") or "").split()
        if "decklist-category-title" in cls:
            self.en, self.buf = "title", ""
        elif "decklist-record-name" in cls:
            self.en, self.buf = "card", ""

    def handle_data(self, data):
        if self.en:
            self.buf += data

    def handle_endtag(self, tag):
        if self.en == "title" and tag == "div":
            self.cat = re.sub(r"\s*\(\d+\)\s*$", "", " ".join(self.buf.split()))
            self.en = None
        elif self.en == "card" and tag == "a":
            self.cards.setdefault(self.cat, []).append(" ".join(self.buf.split()))
            self.en = None


def scrape_destacado(t):
    """Ganador (puesto 1 de las standings finales) con su líder y base."""
    parser = RoundIds("standings-round-selector-container")
    parser.feed(request(f"/Tournament/View/{t['ID']}"))
    rounds = list(dict.fromkeys(parser.ids))
    out = {"id": t["ID"], "name": " ".join((t.get("Name") or "").split()),
           "date": t.get("StartDate"), "status": t.get("Status"),
           "players": t.get("ParticipatingCount"),
           "tipo": "Planetary" if "planetary" in norm(t.get("Name")) else "Showdown"}
    if not rounds:
        return out
    body = datatables_body(STANDING_COLUMNS, length=5, extra={"roundId": rounds[-1]})
    rows = json.loads(request("/Standing/GetRoundStandings", body)).get("data") or []
    rows = [r for r in rows if r.get("Rank") == 1] or rows[:1]
    if not rows:
        return out
    w = rows[0]
    ps = (w.get("Team") or {}).get("Players") or []
    out["winner"] = " / ".join(p.get("Username") or p.get("DisplayName") or "?" for p in ps)
    out["record"] = w.get("MatchRecord")
    decks = w.get("Decklists") or []
    if decks:
        d = decks[0]
        out["decklist"] = d.get("DecklistId")
        try:
            dl = Decklist()
            dl.feed(request(f"/Decklist/View/{d['DecklistId']}"))
            out["leader"] = (dl.cards.get("Leader") or [None])[0]
            out["base"] = (dl.cards.get("Base") or [None])[0]
        except Exception as e:  # noqa: BLE001
            print(f"::warning title=Decklist::{t['ID']}: {e}")
        if not out.get("leader") and " - " in (d.get("DecklistName") or ""):
            lider, base = d["DecklistName"].split(" - ", 1)
            out["leader"], out["base"] = lider.replace(", ", " | ", 1), base
    return out


def destacados(hub, mapa, liga_ids=()):
    prev = {}
    if OUT_DESTACADOS.exists():
        try:
            prev = {x["id"]: x for x in json.loads(OUT_DESTACADOS.read_text())["tournaments"]}
        except Exception:  # noqa: BLE001
            prev = {}
    out = []
    for t in hub:
        nombre = norm(t.get("Name"))
        if not any(k in nombre for k in DESTACADOS):
            continue
        if t["ID"] in liga_ids:   # jugado como fecha de liga (miércoles): no va en Torneos Oficiales
            continue
        old = prev.get(t["ID"])
        if old and old.get("status") == STATUS_TERMINADO and old.get("winner") and t.get("Status") == STATUS_TERMINADO:
            out.append(old)
            continue
        r = scrape_destacado(t)
        print(f"  {r['tipo']} {r['id']} {r['name']}: ganador {r.get('winner')} ({r.get('leader')} / {r.get('base')})")
        out.append(r)
    # Los Showdown solo se muestran si el campeón registró decklist (líder y base)
    out = [r for r in out if r["tipo"] == "Planetary" or r.get("leader")]
    for r in out:
        if r.get("winner"):
            r["winner"] = mapa.get(r["winner"], r["winner"])
    out.sort(key=lambda x: x["date"] or "")
    OUT_DESTACADOS.write_text(json.dumps({"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                          "tournaments": out}, ensure_ascii=False, separators=(",", ":")))
    print(f"Escrito {OUT_DESTACADOS} con {len(out)} torneos destacados")


def fecha_chile(iso):
    d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return d.astimezone(ZoneInfo("America/Santiago")).date().isoformat()


def reglas_extra():
    """Torneos que cuentan para la liga aunque no digan "Liga Weekly".
    Cada regla es {"id": 123} o {"contiene": "showdown", "fecha": "AAAA-MM-DD"} (fecha en Chile)."""
    if not INCLUIR.exists():
        return []
    return json.loads(INCLUIR.read_text()).get("torneos", [])


def preliga():
    """IDs de los weeklies anteriores a la liga (temporada Pre-liga)."""
    if not INCLUIR.exists():
        return set()
    return set(json.loads(INCLUIR.read_text()).get("preliga", []))


def alias():
    """Nombres antiguos -> nombre actual, para jugadores que se cambiaron el nombre en Melee."""
    if not INCLUIR.exists():
        return {}
    return json.loads(INCLUIR.read_text()).get("alias", {})


def aplicar_alias(torneos, mapa):
    for t in torneos:
        juntos = {}
        for u, w, l, d in t["res"]:
            u = mapa.get(u, u)
            a = juntos.setdefault(u, [0, 0, 0])
            a[0] += w; a[1] += l; a[2] += d
        t["res"] = [[u, *v] for u, v in juntos.items()]


def es_extra(t, reglas):
    for r in reglas:
        if "id" in r and r["id"] == t["ID"]:
            return r
        if "contiene" in r and norm(r["contiene"]) in norm(t.get("Name")) and t.get("StartDate"):
            objetivo = datetime.fromisoformat(r["fecha"])
            inicio = datetime.fromisoformat(t["StartDate"].replace("Z", "+00:00")).replace(tzinfo=None)
            if abs(inicio - objetivo) <= timedelta(days=2):
                return r
    return None


def main():
    prev = {}
    if OUT.exists():
        try:
            prev = {x["id"]: x for x in json.loads(OUT.read_text())["tournaments"]}
        except Exception:  # noqa: BLE001
            prev = {}

    hub = json.loads(request(f"/Hub/SearchOrganizationTournaments/{ORG_ID}",
                             urllib.parse.urlencode({"draw": 1, "start": 0, "length": 1000}).encode()))
    reglas = reglas_extra()
    pre = preliga()
    candidatos = []
    for t in hub.get("data") or []:
        if t["ID"] in pre:
            candidatos.append((t, "pre"))
        elif FILTRO in norm(t.get("Name")):
            candidatos.append((t, None))
        else:
            regla = es_extra(t, reglas)
            if regla:
                candidatos.append((t, regla))
    print(f"{len(candidatos)} torneos para la liga en Melee")

    out = []
    usadas = set()
    for t, regla in candidatos:
        old = prev.get(t["ID"])
        if old and old.get("status") == STATUS_TERMINADO and t.get("Status") == STATUS_TERMINADO:
            out.append(old)
            if regla == "pre":
                old["temporada"] = "pre"
            elif regla:
                usadas.add(json.dumps(regla, sort_keys=True))
            continue
        r = scrape_tournament(t)
        if regla == "pre":
            r["temporada"] = "pre"
            regla = None
        if regla and "fecha" in regla and fecha_chile(r["date"]) != regla["fecha"]:
            continue
        if regla:
            usadas.add(json.dumps(regla, sort_keys=True))
            print(f"::notice title=Torneo extra::{r['id']} {r['name']} ({fecha_chile(r['date'])}) incluido en la liga")
        print(f"  {r['id']} {r['name']}: {len(r['res'])} jugadores (status {r['status']})")
        if r["res"]:
            out.append(r)

    for regla in reglas:
        if json.dumps(regla, sort_keys=True) not in usadas:
            print(f"::warning title=Torneo extra no encontrado::{json.dumps(regla, ensure_ascii=False)}")

    if not out:
        sys.exit("No se encontró ningún torneo; no se sobrescribe data.json")

    aplicar_alias(out, alias())
    out.sort(key=lambda x: x["date"])
    payload = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "tournaments": out}
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    print(f"Escrito {OUT} con {len(out)} torneos")

    try:
        liga_ids = {x["id"] for x in out if x.get("temporada") != "pre" and FILTRO not in norm(x["name"])}
        destacados(hub.get("data") or [], alias(), liga_ids)
    except Exception as e:  # noqa: BLE001
        print(f"::warning title=Planetary y Showdowns::{type(e).__name__}: {str(e)[:500]}")


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:  # noqa: BLE001
        # Mensaje visible como anotación en la pestaña Actions
        msg = str(e).replace("\n", " ")[:900]
        print(f"::error title=Scraper::{type(e).__name__}: {msg}")
        raise
