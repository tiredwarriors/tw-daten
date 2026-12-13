#!/usr/bin/env python3
"""
Holt die Spieldaten der VEHL4 vom Verband (vehv.at) und schreibt daten.json
fuer die Homepage der Tired Warriors.

- Nur Python-Standardbibliothek, laeuft in GitHub Actions (siehe .github/workflows/update.yml)
- Optional: API-Key und Referer ueber Umgebungsvariablen (GitHub "Secrets"), nie in den Code schreiben:
    VEHV_API_KEY      der Key vom Verband (leer = ohne Key)
    VEHV_KEY_HEADER   Name des Header-Feldes, Standard "Authorization"
    VEHV_KEY_PREFIX   Vorsatz vor dem Key, Standard "Bearer " ("none" = ohne Vorsatz senden)
    VEHV_REFERER      Referer, den der Verband erwartet (z. B. https://tiredwarriors.at/)
- Test ohne Internet: VEHV_TEST_DIR=ordner (mit games.json und players.json)
"""
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = "https://vehv.at"
LEAGUE_ID = 22          # VEHL4, Saison 2026/27
TEAM_ID = 22            # Tired Warriors
MY_TEAM = "Tired Warriors"
OUT = os.environ.get("TW_OUT", "daten.json")

# Anzeigenamen im Spielplan (die Tabelle zeigt die Verbandsnamen)
SHORT = {
    "EHC Eurojobs Montafon 3": "EHC Montafon",
    "Eishockeyverein Green Hornets": "EHC Green Hornets",
    "EC Galgenfighters Hohenems": "EC Galgenfighters",
}
POS = {"F": "S", "D": "V", "G": "G"}

# Torhueter aus unserem Kader, die der Verband (noch) nicht als Torhueter fuehrt: erscheinen in der Goalie-Liste
# (mit 0 Spielen, bis sie im Tor stehen). Format: (Rueckennummer, "Nachname Vorname")
EXTRA_GOALIES = [(82, "Lipsinic Rafael"), (95, "Wund Stefan")]
SUFFIX = re.compile(r"\s+(?:[FK]\d){1,2}$")   # z. B. "F4F3", "K4K3" hinter Namen
NOT_LIVE = {"scheduled", "finished", "postponed", "cancelled", "canceled"}


# ---------------------------------------------------------------- Abruf
def headers():
    h = {"Accept": "application/json", "User-Agent": "tw-daten/1.0 (tiredwarriors.at)"}
    key = os.environ.get("VEHV_API_KEY", "").strip()
    if key:
        prefix = os.environ.get("VEHV_KEY_PREFIX", "") or "Bearer "
        if prefix.strip().lower() == "none":      # "none" = Key ohne Vorsatz senden
            prefix = ""
        h[os.environ.get("VEHV_KEY_HEADER", "").strip() or "Authorization"] = prefix + key
    ref = os.environ.get("VEHV_REFERER", "").strip()
    if ref:
        h["Referer"] = ref
    return h


def api(path, params):
    test_dir = os.environ.get("VEHV_TEST_DIR")
    if test_dir:
        name = "games.json" if "games" in path else "players.json"
        with open(os.path.join(test_dir, name), encoding="utf-8") as f:
            return json.load(f)["docs"]
    docs, page = [], 1
    while True:
        q = dict(params, limit=200, page=page)
        url = BASE + path + "?" + urllib.parse.urlencode(q)
        req = urllib.request.Request(url, headers=headers())
        with urllib.request.urlopen(req, timeout=60) as r:
            j = json.load(r)
        docs += j.get("docs", [])
        if not j.get("hasNextPage"):
            return docs
        page += 1


# ---------------------------------------------------------------- Hilfen
# Schreibweisen, die bei uns anders als beim Verband stehen sollen (der Verband verwendet kein "ß")
NAMEN = {"Spiess": "Spieß"}


def clean(s):
    s = SUFFIX.sub("", (s or "").strip())
    return NAMEN.get(s, s)


def full(p):                      # "Vorname Nachname"
    return (clean(p.get("firstName")) + " " + clean(p.get("lastName"))).strip()


def table_name(p):                # "Nachname Vorname" (Scorerliste)
    return (clean(p.get("lastName")) + " " + clean(p.get("firstName"))).strip()


def key(p):                       # Vergleichsschluessel: "Spiess" und "Spieß" sind dieselbe Person
    k = table_name(p).lower().replace("ß", "ss")
    return unicodedata.normalize("NFKD", k)


def short(name):
    return SHORT.get(name, name)


def status_of(g):
    s = (g.get("status") or "").lower()
    return "finished" if s == "finished" else ("scheduled" if s in NOT_LIVE else "live")


def is_tw(g):
    return (g["homeTeam"] or {}).get("id") == TEAM_ID or (g["awayTeam"] or {}).get("id") == TEAM_ID


# ---------------------------------------------------------------- Spiel im Kompaktformat
def compact(g):
    res = g.get("result") or {}
    li = g.get("lineup") or {}
    loc = ((g.get("location") or {}).get("name") or "").strip()
    if " - " in loc:                       # "Hard - Eislaufplatz" -> "Eislaufplatz, Hard"
        ort, halle = loc.split(" - ", 1)
        loc = halle.strip() + ", " + ort.strip()
    periods = res.get("periods") or []
    return {
        "id": g.get("id"),
        "status": status_of(g),
        "date": (g.get("dateStart") or "")[:16],
        "home": short(g["homeTeam"]["name"]),
        "away": short(g["awayTeam"]["name"]),
        "loc": loc,
        "res": [res.get("home", 0), res.get("away", 0)],
        "by": res.get("decidedBy", "regulation"),
        "per": [["%d. Hälfte" % (i + 1), p.get("home", 0), p.get("away", 0)] for i, p in enumerate(periods)
                if status_of(g) != "scheduled"],
        "goals": [[x.get("minute"), 0 if x.get("team") == "home" else 1,
                   (x.get("scorer") or {}).get("jerseyNumber"), full(x.get("scorer") or {}),
                   ["%s %s" % (a.get("jerseyNumber"), full(a)) for a in (x.get("assists") or [])],
                   x.get("runningScore"), x.get("strength")] for x in (g.get("goals") or [])],
        "pen": [[x.get("minute"), 0 if x.get("team") == "home" else 1,
                 (x.get("offender") or {}).get("jerseyNumber"), full(x.get("offender") or {}),
                 x.get("length"), x.get("offence")] for x in (g.get("penalties") or [])],
        "li": ({"home": [[p.get("jerseyNumber"), full(p), p.get("position")] for p in (li.get("home") or [])],
                "away": [[p.get("jerseyNumber"), full(p), p.get("position")] for p in (li.get("away") or [])]}
               if (li.get("home") or li.get("away")) else None),
    }


# ---------------------------------------------------------------- Tabelle
def standings(games):
    t = {}
    for g in games:
        for side in ("homeTeam", "awayTeam"):
            n = g[side]["name"]
            t.setdefault(n, dict(name=n, gp=0, won=0, lost=0, wonOT=0, lostOT=0, gf=0, ga=0, points=0))
    for g in games:
        if status_of(g) != "finished":
            continue
        r = g["result"]
        by = r.get("decidedBy", "regulation")
        ot = by in ("overtime", "shootout")
        for me, opp, gf, ga in ((g["homeTeam"]["name"], g["awayTeam"]["name"], r["home"], r["away"]),
                                (g["awayTeam"]["name"], g["homeTeam"]["name"], r["away"], r["home"])):
            row = t[me]
            row["gp"] += 1
            row["gf"] += gf
            row["ga"] += ga
            if gf > ga:
                if ot:
                    row["wonOT"] += 1
                    row["points"] += 2       # Sieg n. Verl./Penalty (falls die Liga anders zaehlt: hier aendern)
                else:
                    row["won"] += 1
                    row["points"] += 3
            else:
                if ot:
                    row["lostOT"] += 1
                    row["points"] += 1
                else:
                    row["lost"] += 1
    rows = sorted(t.values(), key=lambda r: (-r["points"], -(r["gf"] - r["ga"]), -r["gf"], r["name"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return rows


# ---------------------------------------------------------------- Scorer + Goalies
def stats(games, players):
    mine = [g for g in games if is_tw(g) and status_of(g) == "finished"]
    P = {}

    def get(p):
        pid = key(p)      # Kader-Liste und Aufstellungen haben verschiedene IDs -> ueber den Namen zusammenfuehren
        if pid not in P:
            P[pid] = dict(nr=p.get("jerseyNumber"), name=table_name(p), pos=POS.get(p.get("position"), "S"),
                          sp=0, t=0, a=0, ga=0, gsp=0)
        return P[pid]

    for p in players:
        get(p)
    # Wer ist Stamm-Torhueter? (bei zwei Torhuetern im Kader zaehlt der mit den meisten Einsaetzen)
    appear = {}
    for g in mine:
        side = "home" if g["homeTeam"]["id"] == TEAM_ID else "away"
        for p in (g.get("lineup") or {}).get(side) or []:
            k = key(p)
            appear[k] = appear.get(k, 0) + 1
    for g in mine:
        side = "home" if g["homeTeam"]["id"] == TEAM_ID else "away"
        opp = "away" if side == "home" else "home"
        lineup = (g.get("lineup") or {}).get(side) or []
        for p in lineup:
            get(p)["sp"] += 1
        for x in g.get("goals") or []:
            if x.get("team") == side and x.get("scorer"):
                get(x["scorer"])["t"] += 1
                for a in x.get("assists") or []:
                    get(a)["a"] += 1
        goalies = [p for p in lineup if p.get("position") == "G"]
        if goalies:
            gk = max(goalies, key=lambda p: appear.get(key(p), 0))
            row = get(gk)
            row["gsp"] += 1
            row["ga"] += g["result"][opp]

    scorer = [dict(nr=r["nr"], name=r["name"], pos=r["pos"], sp=r["sp"], t=r["t"], a=r["a"], pkt=r["t"] + r["a"])
              for r in P.values() if r["pos"] != "G"]
    scorer.sort(key=lambda r: (r["nr"] is None, r["nr"]))
    extra = {}
    for nr, name in EXTRA_GOALIES:
        k = unicodedata.normalize("NFKD", name.lower().replace("ß", "ss"))
        if k not in P:
            P[k] = dict(nr=nr, name=name, pos="G", sp=0, t=0, a=0, ga=0, gsp=0)
        extra[k] = True
    goalies = [dict(nr=r["nr"], name=r["name"], sp=r["gsp"], ga=r["ga"],
                    gaa=round(r["ga"] / r["gsp"], 2) if r["gsp"] else 0.0)
               for k, r in P.items() if r["pos"] == "G" or r["gsp"] > 0 or k in extra]
    goalies.sort(key=lambda r: (-r["sp"], r["nr"] or 0))
    return scorer, goalies


# ---------------------------------------------------------------- Hauptprogramm
def main():
    games = api("/api/games", {"where[league][equals]": LEAGUE_ID, "depth": 2, "sort": "dateStart"})
    players = api("/api/players", {"where[team][equals]": TEAM_ID, "depth": 0})
    if not games:
        sys.exit("Keine Spiele erhalten - nichts geschrieben")

    scorer, goalies = stats(games, players)
    data = {
        "liga": "VEHL4",
        "saison": "2026/27",
        "tabelle": standings(games),
        "spiele": [compact(g) for g in sorted(games, key=lambda g: g["dateStart"]) if is_tw(g)],
        "scorer": scorer,
        "goalies": goalies,
    }

    # nur schreiben, wenn sich etwas geaendert hat (sonst gaebe es unnoetig viele Aenderungen)
    old = None
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            try:
                old = json.load(f)
            except ValueError:
                old = None
    if old and {k: v for k, v in old.items() if k != "stand"} == data:
        print("Keine Aenderung")
        return
    data["stand"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print("daten.json geschrieben:", data["stand"])


if __name__ == "__main__":
    main()
