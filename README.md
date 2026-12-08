# HC Pilsen Wolves · U12 – přehled pro rodiče

Neoficiální webový přehled výsledků U12 HC Pilsen Wolves: poslední zápas se střelci branek, bilance a forma, tabulka skupiny, příští zápasy, graf úspěšnosti zápasů a seznam výsledků s filtry.

Data se stahují ze stránek Českého hokeje (ceskyhokej.cz). Po zveřejnění na GitHub Pages je GitHub stahuje sám každou hodinu.

## Co je ve složce

| Soubor | K čemu je |
|---|---|
| `index.html` | samotný web |
| `data.json` | stažené zápasy a tabulka |
| `update.py` | skript, který stáhne aktuální data ze svazu (základní část i skupina O umístění) a z CCM ligy |
| `.github/workflows/update.yml` | automatická denní aktualizace a zveřejnění na GitHubu |

## 1. Vyzkoušení u sebe v terminálu

Potřebuješ jen Python 3 (na Macu a Linuxu bývá, na Windows z python.org).

```bash
cd wolves-6-trida
python3 update.py            # stáhne nejnovější výsledky do data.json
python3 -m http.server 8000  # spustí web na tvém počítači
```

Pak otevři v prohlížeči http://localhost:8000. Server ukončíš klávesami Ctrl+C.

## 2. Zveřejnění na internetu (GitHub Pages, zdarma)

Jednorázově:

1. Založ si účet na https://github.com (pokud ho nemáš).
2. Nainstaluj `git` a GitHub CLI `gh` (https://cli.github.com), na Macu `brew install git gh`.
3. Přihlas se: `gh auth login` (vyber GitHub.com, HTTPS a přihlášení přes prohlížeč).

Zveřejnění:

```bash
cd wolves-6-trida
git init -b main
git add .
git commit -m "Přehled 6. třídy Wolves"
gh repo create wolves-6-trida --public --source=. --push
gh api -X POST "repos/{owner}/wolves-6-trida/pages" -f build_type=workflow
gh workflow run update.yml
```

Za 1–2 minuty bude web na adrese:

```
https://TVOJE-JMENO-NA-GITHUBU.github.io/wolves-6-trida/
```

Tento odkaz pošli ostatním rodičům. Průběh nasazení uvidíš příkazem `gh run watch`.

## 3. Jak se web aktualizuje

- **Automaticky:** každou hodinu (vždy kolem 17. minuty) stáhne GitHub nové výsledky a web obnoví. GitHub může spuštění občas o pár minut až desítek minut zpozdit.
- **Hned teď:** `gh workflow run update.yml`
- **Úprava vzhledu:** změň `index.html`, pak `git commit -am "úprava" && git push`.

Když se stažení nepovede (např. svaz změní vzhled svých stránek), web zůstane online se staršími daty.

## Nová sezóna

Na ceskyhokej.cz otevři soutěž, ve které Wolves hrají. Číslo z adresy (např. `.../competition/games/25`) zapiš v `update.py` do `COMPETITION_ID`, pak `git commit -am "nová sezóna" && git push`.

## Poznámka k soukromí

Web je veřejný a u posledního zápasu ukazuje jména střelců a asistentů (dětí) tak, jak je zveřejňuje svaz.
Pokud je tam mít nechceš, nastav v `update.py` hodnotu `SHOW_SCORERS = False` a změnu nahraj (`git commit -am "bez jmen" && git push`).
