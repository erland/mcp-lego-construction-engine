# LEGO Construction Engine

En lokal MCP-server för att sätta ihop verkliga LDraw-delar via placeringsförslag från FormBlocks. En klient kan välja tillåtna delar, skapa modellen, placera delarna, ångra och exportera MPD med byggsteg och dellista. Modeller kan sparas i en extern PostgreSQL-databas eller ligga i processminnet vid lokal testning.

## Vad motorn gör

- Söker mekaniskt verifierade placeringar med LDraw-geometri och FormBlocks.
- Hanterar delurval, ändligt lager per del och färg samt import av setinventarier.
- Stöder relativa placeringsvillkor, symmetri, byggmoment och delmodeller.
- Förhandsvisar delar, kandidater och modeller via MCP.
- Korrigerar monterade delar och exporterar MPD med byggsteg och BOM.
- Erbjuder privat webbportal och täckningsanalys av LEGO-set.

Motorn ansvarar för mekanisk validering och modellens tillstånd; klienten
ansvarar för byggavsikt och val mellan giltiga kandidater. En verifierad
slutpose är inte bevis för fysisk passform, monteringsväg eller rätt byggavsikt.
Rendering av färdiga bygginstruktioner är en separat tjänst, LEGO Renderer.

## Delstöd

Studs och underfästen, axlar, pinnar, clips och stänger, vissa hjul/däck,
gångjärn och rigida minifigursammansättningar stöds när geometrin och
kopplingarna kan verifieras. Kategoritillhörighet garanterar inte stöd
för varje del eller varje koppling. Flexibla delar och generell artikulation
ingår inte. Se [delstöd](docs/part-coverage.md) och
[täckningsanalys](docs/coverage-analysis.md).

## Kör lokalt

Använd Python 3.12, FormBlocks vid revision `792ae9e274b6dd62220626e7ab301c2a181bffb2` och ett uppackat officiellt LDraw-bibliotek. CI använder LDraw 2026-11 och kontrollerar arkivens SHA-256 före användning. Arbetsmiljön behöver bara FormBlocks Python-backend från den låsta revisionen och beroendena i `requirements.txt`.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export PYTHONPATH=/path/to/formblocks/backend
export LDRAW_ROOT=/path/to/ldraw
.venv/bin/python -m lego_engine.mcp_server --ldraw "$LDRAW_ROOT"
```

MCP-klienten startar samma kommando och ansluter via standard in/ut. Skapa en modell med `create_model`, hitta delar med `list_parts` och lägg första delen med `build_step`. Anropa sedan `find_placements` och skicka tillbaka det valda ID:t till `add_part`. Sökning, ändringar och export använder den aktuella revisionen. Vid en ändring ogiltigförklaras tidigare placerings-ID:n. `inspect_model` visar instanser och kontrollutfall. Använd `undo` för den senaste korrigeringen eller placeringen och `export_model` för MPD-innehåll, SHA-256 och dellista. Fältet `complete` gäller bara pilotens avgränsade sökutrymme för de stödda kopplingsfamiljerna och kan vara falskt när budgeten eller svarsgränsen nås.

En verifierad placering har stud- eller axelkontakt inom modellens kontrollprofil och passerar FormBlocks överlappskontroll för slutpositionen. Monteringsvägen och fysisk provbyggnation redovisas som okända respektive oprövade.

## Typiskt MCP-arbetsflöde

1. Identifiera delar och eventuellt fysiskt färglager med katalogverktygen.
2. Skapa modellen med `create_model` och montera första delen med `build_step`.
3. Sök med `find_placements` och ange avsikt med ankare och relevanta villkor.
4. Inspektera kandidater vid behov innan `add_part`.
5. Kontrollera resultatet med `inspect_model` och visuell förhandsvisning.
6. Korrigera eller ångra vid behov; exportera med `export_model`.

## Dokumentation

Välj ämne i stället för att läsa hela dokumentationssamlingen.
Fullständigt [dokumentationsindex](docs/README.md).

| Ämne | Innehåll |
| --- | --- |
| [Delstöd och kopplingsmekanik](docs/part-coverage.md) | Kategorier, kopplingsfamiljer och geometriska begränsningar. |
| [Täckningsanalys](docs/coverage-analysis.md) | CLI, MCP, portal, Rebrickable CSV och identitetsevidens. |
| [Inventarium och delidentifiering](docs/inventory.md) | Delurval, färglager, katalogfilter och import. |
| [Konstruktionsplanering](docs/construction-planning.md) | Områden, reserverade volymer, delval och atomära byggmoment. |
| [Placeringssökning](docs/placement-search.md) | Referensram, relativa villkor, symmetri och diagnostik. |
| [Visuell inspektion](docs/visual-inspection.md) | Förhandsvisning av delar, kandidater och modeller. |
| [Modellredigering](docs/model-editing.md) | Transformationer, byte, snap och korrigering. |
| [Delmodeller](docs/submodels.md) | Separata utkast, gruppmontering och nästlade grupper. |
| [Approximativ referensgeometri](docs/mold-build-inventory.md) | Fysisk identitet, proveniens och strikt läge. |
| [Driftsättning](docs/deployment.md) | HTTPS, OAuth, PostgreSQL och Coolify. |
| [Webbportal](docs/web-portal.md) | Modellhantering och 3D-visning. |
| [Testning](docs/testing.md) | Exempelmodeller, regressioner och CI. |

## Drift och utveckling

För privat HTTPS/MCP, Google OAuth, PostgreSQL och Coolify, se
[driftsättning](docs/deployment.md). För lokal verifiering och CI,
se [testning](docs/testing.md).

- [AGENTS.md](AGENTS.md): arbetsregler, kodkarta och selektiv verifiering.
- [Utvecklingsplan](docs/development-plan.md): planerade och tidigare steg.
- [Dokumentationsindex](docs/README.md): aktuell referens och historiska underlag.

