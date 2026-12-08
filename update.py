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
from datetime import timedelta
import os


def prague_now():
    """Aktuální čas v Praze (GitHub běží v UTC)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Prague")).replace(tzinfo=None)
    except Exception:                       # bez databáze časových pásem: zimní čas UTC+1
        return (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)

COMPETITION_ID = 25            # Liga mladších žáků "A" 2026/27
# části soutěže (skupiny), které se stahují; číslo části je v nabídce "Části soutěže" na ceskyhokej.cz
SVAZ_PARTS = {
    "svaz":  {"part": 2142, "label": "Svaz"},          # Liga mladších žáků "A" sk. 2 2026/27 (základní část)
    "svaz2": {"part": 2309, "label": "Svaz- o umístění"}, # Liga mladších žáků "A" - O umístění sk. 2 2026/27
}
ALL_PARTS = (*SVAZ_PARTS, "ccm")
CLUB_ID = 136                  # HC Pilsen Wolves
TEAM = "HC Pilsen Wolves"
SHOW_SCORERS = True            # False = na webu nebudou jména střelců posledního zápasu

BASE = "https://ceskyhokej.cz"
GAMES_URL = BASE + "/competition/games/{c}?gameListWidget-filter%5Bclub%5D={club}&gameListWidget-filter%5BcompetitionPart%5D={part}"
PAGE_URL = BASE + ("/competition/games/{c}?gameListWidget-page={p}&gameListWidget-filter%5Bclub%5D={club}"
                   "&gameListWidget-filter%5BcompetitionPart%5D={part}&do=gameListWidget-changePage")
STANDINGS_URL = BASE + "/competition/standings/{c}?extendedCompetitionStandingsWidget-competitionPartId={part}"
OUT = Path(__file__).with_name("data.json")

# ---- CCM Tournament League (data ze systému Kreezee Sports, který používá ccmleague.cz) ----
# Na novou sezónu: CCM_SEASON_ID se změní samo (bere se sezóna podle dnešního data);
# při změně kategorie stačí upravit CCM_HOST (2015 = U12, 2016 = U11, 2017 = U10).
CCM = True                     # False = CCM liga se nestahuje
CCM_HOST = "https://ccm-tournament-league-2015.kreezee-sports.com"
CCM_SOLUTION = 23514           # číslo soutěže U12 v systému Kreezee
CCM_TEAM_ID = 138842           # "Pilsen Wolves"
CCM_NAME = "CCM liga"
CCM_PAGE = "https://ccmleague.cz/kategorie-u12/"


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
    lm = LIVE_RE.search(rest_before_date) if own_date is None else None
    live = bool(lm)
    s = SCORE_RE.match(rest_before_date + " ")
    per = PER_RE.search(rest_before_date)
    # odehraný = má skóre i výsledky třetin; budoucí zápasy mají jen "0 0";
    # rozehraný si průběžné skóre ponechá (na webu s nápisem "hraje se")
    if not live and not per:
        s = None
    state = ""
    if live:
        sm = re.search(r"\d\.\s*třetin\w*|prodloužení|nájezdy?|přestávka", rest_before_date, re.I)
        state = sm.group(0) if sm else lm.group(0)
    kind = ""
    if live:
        pass
    elif re.search(r"\b(sn|SN|nájezd)", rest_before_date):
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
        "periods": per.group(1) if (s and per and not live) else "",
        "type": kind if s else "",
        "url": f"{BASE}/game/detail/{gid}",
        "live": live,
        "state": state,
    }


def scrape_games(part):
    games = {}
    for p in range(1, 15):
        url = (GAMES_URL.format(c=COMPETITION_ID, club=CLUB_ID, part=part) if p == 1
               else PAGE_URL.format(c=COMPETITION_ID, p=p, club=CLUB_ID, part=part))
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
            elif tok[0] == "game" and (tok[1] not in games or games[tok[1]]["round"] is None):
                # zápas z kalendáře nahoře na stránce nemá kolo; v seznamu níž se přepíše
                g = parse_game(tok[1], tok[2], rnd, comp, day)
                if g and TEAM in (g["home"], g["away"]):
                    new += tok[1] not in games
                    games[tok[1]] = g
        print(f"  strana {p}: {new} zápasů")
        if new == 0:
            break
    # zápas bez kola je jen z kalendáře nahoře na stránce (ten nefiltruje skupinu) → nepatří sem
    return sorted((g for g in games.values() if g["round"] is not None), key=lambda g: (g["date"], g["time"]))


def scrape_standings(part, games=()):
    url = STANDINGS_URL.format(c=COMPETITION_ID, part=part)
    f = Flat()
    f.feed(get(url))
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
            return {"name": heading, "rows": rows, "url": url}
    # svaz tabulku ukáže až po prvním odehraném zápase skupiny; do té doby týmy s nulami
    if games and not any(g["hs"] is not None for g in games):
        teams = sorted({t for g in games for t in (g["home"], g["away"])}, key=lambda t: (t != TEAM, t))
        rows = [{"pos": i + 1, "team": t, "z": "0", "v": "0", "r": "0", "p": "0", "score": "0:0", "b": "0"}
                for i, t in enumerate(teams)]
        return {"name": games[0]["competition"], "rows": rows, "url": url}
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


def get_json(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (prehled-wolves-6-trida)",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


CCM_PERIOD_MIN = 15            # délka třetiny v CCM lize (minuty)


def scrape_ccm_goals(gid):
    """Branky zápasu CCM ze stránky zápasu (data jsou v ní vložená jako JSON).
    Bere se jen čas, třetina, tým, jméno a číslo střelce a jména asistentů – nic jiného o hráčích."""
    html = get(f"{CCM_HOST}/scores/game-{gid}")
    k = html.find('"eventList":[')
    if k < 0:
        return []
    events, _ = json.JSONDecoder().raw_decode(html, k + len('"eventList":'))
    # jména a čísla hráčů ze soupisek (jen id → jméno, číslo)
    names = {}
    for m in re.finditer(r'"id":(\d+),"leagueId":\d+,"typeStarId":\d+,"number":"([^"]*)"[^{}]*?'
                         r'"firstName":"([^"]*)","lastName":"([^"]*)"', html):
        names[int(m.group(1))] = (f"{m.group(3)} {m.group(4)}".strip(), m.group(2))
    goals = []
    for e in events:
        if e.get("eventTypeId") != 1:                 # 1 = gól
            continue
        p = e.get("periodId") or 0
        hh, mm, ss = (int(x) for x in (e.get("time") or "0:0:0").split(":"))
        sec = hh * 3600 + mm * 60 + ss
        if p == 5:
            label = "nájezdy"
        elif sec:                                     # čas od začátku třetiny → minuta zápasu
            tot = (p - 1) * CCM_PERIOD_MIN * 60 + sec
            label = f"{tot // 60}:{tot % 60:02d}"
        else:
            label = "prodl." if p == 4 else f"{p}. tř."
        who = lambda st: names.get(st["playerId"], ("", ""))
        scorer = next((s for s in e.get("statList", []) if s.get("statTypeId") == 6), None)
        assists = [who(s)[0] for s in e.get("statList", []) if s.get("statTypeId") == 7]
        name, num = who(scorer) if scorer else ("", "")
        goals.append({
            "time": label,
            "order": p * 10000 + sec * 10 + len(goals) / 1000,   # pořadí: třetina, čas, pořadí v zápise
            "us": e.get("teamId") == CCM_TEAM_ID,
            "score": "",
            "scorer": (f"#{num} " if num else "") + (name.title() if name.isupper() else name),
            "assists": ", ".join(a for a in assists if a),
            "situation": "",
        })
    goals.sort(key=lambda g: g["order"])
    return goals


def scrape_ccm():
    """Zápasy Wolves a tabulka jejich skupiny v CCM Tournament League."""
    api = f"{CCM_HOST}/api/v2/solutions/{CCM_SOLUTION}"
    today = prague_now().date().isoformat()
    seasons = get_json(f"{api}/seasons")
    season = next((s for s in seasons if s["StartingDate"][:10] <= today <= s["EndingDate"][:10]), None) \
        or max(seasons, key=lambda s: s["StartingDate"])
    sched = get_json(f"{api}/seasons/{season['Id']}/schedule")

    def kind(x):                      # PeriodId: 1–3 třetiny, 5 nájezdy, jiné vyšší (4, 9) prodloužení
        p = x.get("PeriodId") or 0
        return "SN" if p == 5 else "P" if p > 3 else ""

    def played(x):
        return bool(x.get("Final")) and x.get("LocalResult") is not None

    games, group = [], None
    for x in sched:
        if CCM_TEAM_ID not in (x["LocalTeamId"], x["VisitorTeamId"]):
            continue
        us_home = x["LocalTeamId"] == CCM_TEAM_ID
        group = group or (x["LocalDivision"] if us_home else x["VisitorDivision"])
        fin = played(x)
        # rozehraný = dnešní, nedohraný a už má stav hry nebo nějaký gól
        live = (not fin and x["Date"][:10] == today
                and (x.get("StatusId") not in (None, 1) or bool(x.get("LocalResult") or x.get("VisitorResult"))))
        per = x.get("PeriodId") or 0
        state = (f"{per}. třetina" if 1 <= per <= 3 else "prodloužení" if per == 4 else "nájezdy" if per == 5 else "") if live else ""
        games.append({
            "id": f"ccm-{x['Id']}",
            "round": None,
            "competition": CCM_NAME,
            "date": x["Date"][:10],
            "time": (x.get("StartTime") or "")[:5],
            "home": TEAM if us_home else x["LocalTeamName"],
            "away": x["VisitorTeamName"] if us_home else TEAM,
            "hs": x["LocalResult"] if (fin or live) else None,
            "as": x["VisitorResult"] if (fin or live) else None,
            "periods": "",
            "type": kind(x) if fin else "",
            "place": x.get("SportCenterName") or "",
            "url": f"{CCM_HOST}/scores/game-{x['Id']}",
            "live": live,
            "state": state,
        })
    games.sort(key=lambda g: (g["date"], g["time"]))
    # dva zápasy Wolves ve stejný den a stejný čas = liga čas ještě nezadala (výchozí 8:00) → čas nezobrazovat
    seen_slots = {}
    for g in games:
        seen_slots[(g["date"], g["time"])] = seen_slots.get((g["date"], g["time"]), 0) + 1
    for g in games:
        if seen_slots[(g["date"], g["time"])] > 1:
            g["time"] = ""

    # branky: stáhnou se jen u nových zápasů a zápasů z posledních 3 dnů, jinak se převezmou z minula
    if SHOW_SCORERS:
        try:
            old = {g["id"]: g.get("goals") for g in (json.loads(OUT.read_text("utf-8")).get("ccm") or {}).get("games", [])}
        except Exception:
            old = {}
        recent = prague_now().date().toordinal() - 3
        for g in games:
            if g["hs"] is None:
                continue
            cached = old.get(g["id"])
            fresh = datetime.fromisoformat(g["date"]).date().toordinal() >= recent
            if cached is not None and not fresh:
                g["goals"] = cached
                continue
            try:
                g["goals"] = scrape_ccm_goals(g["id"].removeprefix("ccm-"))
            except Exception as e:
                print(f"  ! branky zápasu {g['id']} se nepodařilo stáhnout: {e}", file=sys.stderr)
                if cached is not None:
                    g["goals"] = cached

    # tabulka skupiny spočítaná ze všech dohraných zápasů (body podle pravidel sezóny)
    par = {p["Code"]: p["Value"] for p in season.get("Parameters", [])}
    pts = lambda k, d: int(par.get(k) or d)
    tab = {}
    for x in sched:
        if x["LocalDivision"] != group or x["VisitorDivision"] != group or not played(x):
            continue
        h, a, k = x["LocalResult"], x["VisitorResult"], kind(x)
        for tid, name, gf, ga in ((x["LocalTeamId"], x["LocalTeamName"], h, a), (x["VisitorTeamId"], x["VisitorTeamName"], a, h)):
            t = tab.setdefault(tid, {"team": TEAM if tid == CCM_TEAM_ID else name, "z": 0, "v": 0, "r": 0, "p": 0, "gf": 0, "ga": 0, "b": 0})
            t["z"] += 1; t["gf"] += gf; t["ga"] += ga
            pre = {"P": "OT", "SN": "SO"}.get(k, "REG")
            if gf > ga:
                t["v"] += 1; t["b"] += pts(pre + "POINTVICTORY", 2)
            elif gf < ga:
                t["p"] += 1; t["b"] += pts(pre + "POINTDEFEAT", 1 if k else 0)
            else:
                t["r"] += 1; t["b"] += pts("REGPOINTNULL", 1)
    # oficiální čísla ligy (stejná, jaká ukazuje web ligy); když nejsou, zůstane výpočet výše
    # statTypeId: 1 vstřelené, 2 obdržené, 5 zápasy, 6 výhry, 15 body
    try:
        st = get_json(f"https://api.kreezee.com/api/solution/{CCM_SOLUTION}/team/statistics"
                      f"?seasonId={season['Id']}&pageSize=1000&page=1")["results"]
        official = {}
        for t in st:
            if t.get("division") != group:
                continue
            s = {x["statTypeId"]: int(x["value"] or 0) for x in t["stats"]}
            if not s.get(5):
                continue
            official[t["id"]] = {"team": TEAM if t["id"] == CCM_TEAM_ID else t["name"], "z": s[5], "v": s[6], "r": 0,
                                 "p": s[5] - s[6], "gf": s[1], "ga": s[2], "b": s[15]}
        if official:
            tab = official
    except Exception as e:
        print(f"  ! oficiální tabulka CCM nedostupná ({e}), počítám ji z výsledků", file=sys.stderr)
    order = sorted(tab.values(), key=lambda t: (-t["b"], -(t["gf"] - t["ga"]), -t["gf"], t["team"]))
    rows = [{"pos": i + 1, "team": t["team"], "z": str(t["z"]), "v": str(t["v"]), "r": str(t["r"]), "p": str(t["p"]),
             "score": f"{t['gf']}:{t['ga']}", "b": str(t["b"])} for i, t in enumerate(order)]
    name = f"{CCM_NAME} U12 · {(group or '').replace('2015 - Group', 'skupina')} {season['Name'].replace('-', '/')}".strip()
    return {"competition": CCM_NAME, "games": games, "team_id": CCM_TEAM_ID,
            "standings": {"name": name, "rows": rows, "url": CCM_PAGE} if rows else None}


def load_old():
    try:
        return json.loads(OUT.read_text("utf-8"))
    except Exception:
        return {}


def scrape_svaz(key, old_part):
    """Zápasy, tabulka a branky posledního zápasu jedné části svazové soutěže."""
    part = SVAZ_PARTS[key]["part"]
    print(f"Stahuji zápasy ({SVAZ_PARTS[key]['label']})…")
    games = scrape_games(part)
    if not games:
        print("  ! žádné zápasy, ponechávám stará data", file=sys.stderr)
        return old_part
    print("Stahuji tabulku…")
    standings = scrape_standings(part, games)
    if not standings:
        print("  ! tabulku se nepodařilo najít, ponechávám starou", file=sys.stderr)
        standings = (old_part or {}).get("standings")
    played = [g for g in games if g["hs"] is not None]
    if SHOW_SCORERS and played:
        last = played[-1]
        print(f"Stahuji branky posledního zápasu ({last['date']})…")
        try:
            last["goals"] = scrape_goals(last)
            print(f"  {len(last['goals'])} branek")
        except Exception as e:
            print(f"  ! branky se nepodařilo stáhnout: {e}", file=sys.stderr)
    comp = next((g["competition"] for g in games if g.get("competition")), "")
    return {"competition": comp, "label": SVAZ_PARTS[key]["label"], "games": games, "standings": standings,
            "source": GAMES_URL.format(c=COMPETITION_ID, club=CLUB_ID, part=part)}


def main(parts=ALL_PARTS):
    """parts: co stáhnout – "svaz", "svaz2", "ccm"; zbytek se převezme z minulého data.json."""
    old = load_old()
    # základní část svazu je kvůli starším verzím webu uložená přímo nahoře (games, standings)
    svaz = {"competition": old.get("competition", ""), "games": old.get("games") or [],
            "standings": old.get("standings"), "source": old.get("source", "")}
    if "svaz" in parts:
        svaz = scrape_svaz("svaz", svaz)
        if not svaz["games"]:
            sys.exit("Nenašel jsem žádné zápasy – data.json nechávám beze změny.")
    extra = {}
    for key in SVAZ_PARTS:
        if key == "svaz":
            continue
        extra[key] = old.get(key)
        if key in parts:
            try:
                extra[key] = scrape_svaz(key, old.get(key))
            except Exception as e:
                print(f"  ! {key} se nepodařilo stáhnout ({e}), ponechávám stará data", file=sys.stderr)
    ccm = old.get("ccm")
    if CCM and "ccm" in parts:
        print("Stahuji CCM ligu…")
        try:
            ccm = scrape_ccm()
            done = sum(g["hs"] is not None for g in ccm["games"])
            print(f"  {len(ccm['games'])} zápasů ({done} odehraných), tabulka: {len((ccm['standings'] or {}).get('rows', []))} týmů")
        except Exception as e:
            print(f"  ! CCM ligu se nepodařilo stáhnout ({e}), ponechávám stará data", file=sys.stderr)
    now = datetime.now(timezone.utc).isoformat(timespec="minutes")
    data = {
        "team": TEAM,
        "competition": svaz["competition"],
        # "updated" = poslední úplná (hodinová) aktualizace, "live_updated" = poslední stažení během zápasu
        "updated": now if set(parts) >= set(ALL_PARTS) else old.get("updated", now),
        "live_updated": now,
        "source": svaz["source"],
        "games": svaz["games"],
        "standings": svaz["standings"],
        **extra,
        "ccm": ccm,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    counts = ", ".join(f"{k} {len((data.get(k) or {}).get('games') or [])}" for k in extra)
    print(f"Hotovo ({' + '.join(parts)}): svaz {len(svaz['games'])}, {counts}, CCM {len((ccm or {}).get('games') or [])} zápasů, uloženo do {OUT.name}.")


def match_window(g, now):
    """Je teď "doba utkání" tohoto zápasu? Hraje se, nebo 15 min před začátkem až 2,5 h po něm;
    u zápasu bez známého času (CCM turnaje) dnes 7–20 h."""
    if g.get("live"):
        return True
    if g.get("date") != now.date().isoformat() or g.get("hs") is not None:
        return False                                   # jiný den, nebo už dohraný
    if g.get("time"):
        start = datetime.fromisoformat(f"{g['date']}T{g['time']}")
        return start - timedelta(minutes=15) <= now <= start + timedelta(minutes=150)
    return 7 <= now.hour < 20


def what_to_update():
    """Co stáhnout při tomto (15minutovém) spuštění: jednou za hodinu všechno,
    jinak jen soutěž, jejíž zápas se právě hraje. Vrací (seznam částí, důvod)."""
    d = load_old()
    if not d:
        return list(ALL_PARTS), "data.json chybí"
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(d["updated"])
        if age > timedelta(minutes=55):
            return list(ALL_PARTS), f"hodinová aktualizace (poslední před {int(age.total_seconds() // 60)} min)"
    except Exception:
        return list(ALL_PARTS), "neznámý čas poslední aktualizace"
    now = prague_now()
    parts, why = [], []
    sources = [("svaz", d.get("games") or [])]
    sources += [(k, (d.get(k) or {}).get("games") or []) for k in SVAZ_PARTS if k != "svaz"]
    sources += [("ccm", (d.get("ccm") or {}).get("games") or [])]
    for part, gs in sources:
        hit = next((g for g in gs if match_window(g, now)), None)
        if hit:
            parts.append(part)
            why.append(f"{part}: {hit['home']} – {hit['away']}{' (hraje se)' if hit.get('live') else ''}")
    return parts, ("doba utkání – " + "; ".join(why)) if parts else "mimo zápas, poslední aktualizace je čerstvá"


if __name__ == "__main__":
    if "--check" in sys.argv:              # jen rozhodnutí pro GitHub (spouští se každých 15 minut)
        parts, why = what_to_update()
        print(("STAHUJI " + " + ".join(parts) + " – " if parts else "NESTAHUJI – ") + why)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write(f"run={'true' if parts else 'false'}\nparts={','.join(parts)}\n")
    else:
        # --parts=svaz / --parts=ccm stáhne jen jednu soutěž, bez parametru obě
        arg = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--parts=")), "")
        main(tuple(p for p in arg.split(",") if p) or ALL_PARTS)
