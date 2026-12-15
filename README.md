# LEGO Construction Engine

En lokal MCP-server för att sätta ihop verkliga LDraw-delar via placeringsförslag från FormBlocks. En klient kan välja tillåtna delar, skapa modellen, placera delarna, ångra och exportera MPD med byggsteg och dellista. Modellerna finns i processens minne under den lokala MCP-sessionen.

Piloten stöder upprätt montering med studs på åtta vanliga klossar och plattor. En utelämnad lista betyder alla åtta. Om klienten anger del-ID:n gäller listan för sökning, första placering och efterföljande placeringar. En tom lista är giltig. Färg är en LDraw-kod för den digitala modellen och säger inget om tillverkade färgvarianter. Antalskvoter ingår senare om det behövs.

## Kör lokalt

Använd Python 3.12, FormBlocks vid revision `792ae9e274b6dd62220626e7ab301c2a181bffb2` och ett uppackat officiellt LDraw-bibliotek. CI använder LDraw 2026-11 och kontrollerar arkivens SHA-256 före användning. Arbetsmiljön behöver bara FormBlocks Python-backend från den låsta revisionen och beroendena i `requirements.txt`.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export PYTHONPATH=/path/to/formblocks/backend
export LDRAW_ROOT=/path/to/ldraw
.venv/bin/python -m lego_engine.mcp_server --ldraw "$LDRAW_ROOT"
```

MCP-klienten startar samma kommando och ansluter via standard in/ut. Skapa en modell med `create_model`, hitta delar med `list_parts` och lägg första delen med `seed_part`. Anropa sedan `find_placements` och skicka tillbaka det valda ID:t till `add_part`. Sökning, ändringar och export använder den aktuella revisionen. Vid en ändring ogiltigförklaras tidigare placerings-ID:n. `inspect_model` visar instanser och kontrollutfall. Använd `undo` för den senaste placeringen och `export_model` för MPD-innehåll, SHA-256 och dellista. Fältet `complete` gäller bara pilotens sökutrymme för upprätta placeringar och kan vara falskt när budgeten eller svarsgränsen nås.

En verifierad placering har avsedd studkontakt och passerar FormBlocks överlappskontroll för slutpositionen. Monteringsvägen och fysisk provbyggnation redovisas som okända respektive oprövade.

## Verifiera den låga muren

```bash
WALL_MPD=wall.mpd .venv/bin/python -m unittest discover -s tests -v
```

Testet bygger muren med verkliga delar över MCP, kontrollerar delurval och kollision, ångrar en placering och exporterar modellen igen. CI läser den exporterade filen med LEGO Renderers egen förkontroll. Själva renderingstjänsten är separat.

## Nästa leverans

Före fjärrdrift införs Google-inloggning, en allowlist och modellåtkomst per konto, med test i den faktiska MCP-klienten.
