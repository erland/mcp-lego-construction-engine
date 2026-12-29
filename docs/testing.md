# Testning och exempelmodeller

## Kontroll av hela katalogen

`tests/fixtures/catalog-connectors.txt` innehåller alla katalogdelars fästen. Arbetsflödet `catalog.yml` jämför koden med den, i fyra parallella jobb, vid PR:er som rör motorn och visar vad som lagts till eller försvunnit; nya undersidesfästen provmonteras med en 1×1-platta (resultatet redovisas men fäller inte bygget i sig). Är skillnaden avsedd, kör `python scripts/catalog-connectors.py update --mount` med testmiljön (cirka 5 minuter på fyra kärnor) och checka in filen. Ändringar i kollisionskontrollen syns bara på de nya fästena.

## Byggsidan i webbläsare

`tests/test_builder_browser.py` kör byggsidan i Chromium: montera, ångra, flytta, vrida, byta färg, ta bort, dra, delar som följer med, glidande delar, lös placering, stötdämpare, universalknut och mobilbredd. CI kör dem i det egna jobbet `builder`. Annars hoppas de över. Lokalt, efter `setup-dev.sh`:

```bash
python -m pip install -r requirements-browser.txt && python -m playwright install chromium
LEGO_TEST_BROWSER=1 python -m unittest discover -s tests -p test_builder_browser.py -v
```

## Verifiera exempelmodellerna

`bash scripts/setup-dev.sh` hämtar samma FormBlocks och LDraw som CI, skapar en virtuell miljö och skriver ut hur miljön aktiveras. Allt hamnar i `.cache/dev` om ingen annan mapp anges.

Hela sviten körs med `scripts/run-tests.py`, som CI gör: varje testfil körs i
en egen process, en per processorkärna. Kommandot nedan kör dem i stället i en
följd.

```bash
WALL_MPD=wall.mpd CAR_MPD=car.mpd FRAME_MPD=frame.mpd CLIPS_MPD=clips.mpd HATCH_MPD=hatch.mpd BODYWORK_MPD=bodywork.mpd .venv/bin/python -m unittest discover -s tests -v
```

Murscenariot bygger med verkliga delar över MCP, kontrollerar delurval och kollision, ångrar en placering och exporterar modellen igen. Separata scenarier bygger bland annat en bil med två axlar och fyra hjul och visar att ett upptaget hjulläge avvisas. Balkramen provas med två balklängder och båda typerna av pinnar. Testet avvisar ett upptaget läge och pinnar i kryssaxelhål. Clipstestet placerar tre olika clips på samma stång, avvisar redan upptagna lägen och provar att placera en annan stång i ett befintligt clip. Lucktestet kontrollerar två kombinationer av gångjärnshalvor och exporterar en lucka i 135° öppningsvinkel. Karossprovet bygger vindruta, panel och formad kil på chassit från LEGO 60312. CI läser exempelmodellernas MPD-filer med LEGO Renderers förkontroll. Själva renderingstjänsten är separat.

MCP-integrationsscenarierna är uppdelade efter modellbygge, katalog/lager,
placering/redigering, kopplingar, kaross och hjul. Varje scenario startar
en egen MCP-server med isolerat modelltillstånd; endast geometrins
diskcache återanvänds inom testklassen. De befintliga MPD-utdatafilerna
produceras i samma scenarier som tidigare. Kör en specifik
regressionskontroll (med samma `PYTHONPATH` och `LDRAW_ROOT` som för hela
testsviten):

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_mcp_placement.py' -k placement_diagnostics -v
```
