#!/usr/bin/env python3
"""Stáhne zápasy a tabulku U12 HC Pilsen Wolves z ceskyhokej.cz a uloží je do data.json.

Spuštění:  python3 update.py
Jen standardní knihovna Pythonu 3.9+, nic se neinstaluje.
Na začátku nové sezóny stačí změnit COMPETITION_ID (číslo v adrese soutěže na ceskyhokej.cz).
"""
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

COMPETITION_ID = 25            # Liga mladších žáků "A" sk. 2 2026/27
CLUB_ID = 136                  # HC Pilsen Wolves
TEAM = "HC Pilsen Wolves"
SHOW_SCORERS = True            # False = na webu nebudou jména střelců posledního zápasu

BASE = "https://ceskyhokej.cz"
GAMES_URL = BASE + "/competition/games/{c}?gameListWidget-filter%5Bclub%5D={club}"
PAGE_URL = BASE + "/competition/games/{c}?gameListWidget-page={p}&gameListWidget-filter%5Bclub%5D={club}&do=gameListWidget-changePage"
STANDINGS_URL = BASE + "/competition/standings/{c}"
OUT = Path(__file__).with_name("data.json")


def get(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (prehled-wolves-6-trida)",
        "Accept-Language": "cs,en;q=0.5",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


US_MARK = " \u2063us"           # neviditelná značka: buňka obsahuje odkaz na náš klub


def clean(s):
    return s.replace(US_MARK, "").strip()


def norm(s):
    return re.sub(r"\s+([,.])", r"\1", " ".join(s.split()))


class Flat(HTMLParser):
    """Rozloží stránku na sled textů, odkazů na zápasy a tabulek."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tokens = []          # ('text', s) | ('game', id, text) | ('table', rows)
        self.skip = 0
        self.link = None          # [id, [texty]]
        self.table = None         # list řádků
        self.row = None
        self.cell = None
        self.cell_us = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript"):
            self.skip += 1
        elif tag == "a":
            href = a.get("href") or ""
            m = re.search(r"/game/detail/(\d+)", href)
            if m and self.link is None:
                self.link = [m.group(1), []]
            if self.cell is not None and re.search(rf"/club/detail/{CLUB_ID}(?:\D|$)", href):
                self.cell_us = True
        elif tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            self.cell_us = False

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.link is not None:
            self.tokens.append(("game", self.link[0], norm(" ".join(self.link[1]))))
            self.link = None
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(norm(" ".join(self.cell)) + (US_MARK if self.cell_us else ""))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            if self.row:
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tokens.append(("table", self.table))
            self.table = None

    def handle_data(self, data):
        if self.skip:
            return
        if self.link is not None:
            self.link[1].append(data)
        if self.cell is not None:
            self.cell.append(data)
        if self.link is None and self.table is None and data.strip():
            self.tokens.append(("text", norm(data)))


GAME_RE = re.compile(r"^(?P<home>.+?) - (?P<away>.+?) (?P=home) (?P<rest>.*)$")
DATE_RE = re.compile(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})(?:,?\s*(\d{1,2}:\d{2}))?")
SCORE_RE = re.compile(r"^(\d{1,2}) (\d{1,2}) ")   # skóre stojí hned za jménem domácích
# zápas se právě hraje (např. "2. třetina", "přestávka", "LIVE")
LIVE_RE = re.compile(r"\d\.\s*třetin|prodloužení|nájezd|přestávk|probíhá|\bLIVE\b|\bŽIVĚ\b", re.I)
PER_RE = re.compile(r"((?:\d{1,2}:\d{1,2})(?:,\s*\d{1,2}:\d{1,2})+)")


def parse_game(gid, text, rnd, comp, day=None):
    t = re.sub(r"\s*arrow\s*$", "", text)
    m = GAME_RE.match(t)
    own_date = DATE_RE.search(t)
    d = own_date or day               # rozehraný zápas nemá v textu datum, bere se z nadpisu dne
    if not m or not d:
        print(f"  ! nerozpoznaný zápas {gid}: {t[:90]}", file=sys.stderr)
        return None
    home, away, rest = m.group("home"), m.group("away"), m.group("rest")
    rest_before_date = rest[: rest.find(d.group(0))] if d.group(0) in rest else rest
    # rozehraný = v textu chybí datum a je tam stav hry; dohraný zápas v prodloužení
    # nebo na nájezdy datum má, takže se za rozehraný omylem nepovažuje
    live = own_date is None and bool(LIVE_RE.search(rest_before_date))
    s = SCORE_RE.match(rest_before_date + " ")
    per = PER_RE.search(rest_before_date)
    # odehraný = má skóre i výsledky třetin a neběží; budoucí zápasy mají jen "0 0"
    if live or not per:
        s = None
    kind = ""
    if re.search(r"\b(sn|SN|nájezd)", rest_before_date):
        kind = "SN"
    elif re.search(r"\b(pp|PP|prodl)", rest_before_date):
        kind = "P"
    return {
        "id": gid,
        "round": rnd,
        "competition": comp,
        "date": f"{d.group(3)}-{int(d.group(2)):02d}-{int(d.group(1)):02d}",
        "time": d.group(4) or "",
        "home": home,
        "away": away,
        "hs": int(s.group(1)) if s else None,
        "as": int(s.group(2)) if s else None,
        "periods": per.group(1) if (s and per) else "",
        "type": kind if s else "",
        "url": f"{BASE}/game/detail/{gid}",
        "live": live,
    }


def scrape_games():
    games, seen = [], set()
    for p in range(1, 15):
        url = GAMES_URL.format(c=COMPETITION_ID, club=CLUB_ID) if p == 1 else PAGE_URL.format(c=COMPETITION_ID, p=p, club=CLUB_ID)
        f = Flat()
        f.feed(get(url))
        rnd, comp, new, day = None, "", 0, None
        for tok in f.tokens:
            if tok[0] == "text":
                dm = DATE_RE.search(tok[1])
                if dm and not dm.group(4):        # nadpis dne (datum bez času)
                    day = dm
                m = re.search(r"(\d+)\.\s*kolo(?:\s*-\s*(.+))?", tok[1])
                if m:
                    rnd = int(m.group(1))
                    comp = (m.group(2) or comp).strip()
            elif tok[0] == "game" and tok[1] not in seen:
                g = parse_game(tok[1], tok[2], rnd, comp, day)
                if g and TEAM in (g["home"], g["away"]):
                    seen.add(tok[1])
                    games.append(g)
                    new += 1
        print(f"  strana {p}: {new} zápasů")
        if new == 0:
            break
    games.sort(key=lambda g: (g["date"], g["time"]))
    return games


def scrape_standings():
    f = Flat()
    f.feed(get(STANDINGS_URL.format(c=COMPETITION_ID)))
    heading = ""
    for tok in f.tokens:
        if tok[0] == "text" and re.search(r"sk\.\s*\d|Liga", tok[1]):
            heading = tok[1]
        if tok[0] != "table":
            continue
        rows = []
        for r in tok[1]:
            if len(r) >= 8 and re.match(r"^\d+\.?$", r[0]):
                r = [clean(c) for c in r]
                rows.append({"pos": int(r[0].rstrip(".")), "team": r[1], "z": r[2], "v": r[3],
                             "r": r[4], "p": r[5], "score": r[6], "b": r[7]})
        if any(TEAM in x["team"] for x in rows):
            return {"name": heading, "rows": rows, "url": STANDINGS_URL.format(c=COMPETITION_ID)}
    return None


def scrape_goals(game):
    """Branky jednoho zápasu ze stránky detailu (tabulky se sloupci ČAS, TÝM, STAV, BRANKY, ASISTENCE, TYP GÓLU)."""
    f = Flat()
    f.feed(get(game["url"]))
    goals = []
    for tok in f.tokens:
        if tok[0] != "table" or not tok[1]:
            continue
        head = " ".join(clean(c) for c in tok[1][0]).upper()
        if "ČAS" not in head or "BRANK" not in head:
            continue
        for r in tok[1][1:]:
            if len(r) < 4 or not re.match(r"^\d{1,3}:\d{2}$", clean(r[0])):
                continue
            goals.append({
                "time": clean(r[0]),
                "us": US_MARK in r[1],
                "score": clean(r[2]),
                "scorer": clean(r[3]),
                "assists": clean(r[4]) if len(r) > 4 else "",
                "situation": clean(r[5]) if len(r) > 5 else "",
            })
    return goals


def main():
    print("Stahuji zápasy…")
    games = scrape_games()
    print("Stahuji tabulku…")
    standings = scrape_standings()
    if not games:
        sys.exit("Nenašel jsem žádné zápasy – data.json nechávám beze změny.")
    if not standings:
        print("  ! tabulku se nepodařilo najít, ponechávám starou", file=sys.stderr)
        try:
            standings = json.loads(OUT.read_text("utf-8")).get("standings")
        except Exception:
            standings = None
    played = [g for g in games if g["hs"] is not None]
    if SHOW_SCORERS and played:
        last = played[-1]
        print(f"Stahuji branky posledního zápasu ({last['date']})…")
        try:
            last["goals"] = scrape_goals(last)
            print(f"  {len(last['goals'])} branek")
        except Exception as e:
            print(f"  ! branky se nepodařilo stáhnout: {e}", file=sys.stderr)
    comp = next((g["competition"] for g in games if g["competition"]), "")
    data = {
        "team": TEAM,
        "competition": comp,
        "updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "source": GAMES_URL.format(c=COMPETITION_ID, club=CLUB_ID),
        "games": games,
        "standings": standings,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    print(f"Hotovo: {len(games)} zápasů ({len(played)} odehraných), uloženo do {OUT.name}.")


if __name__ == "__main__":
    main()
