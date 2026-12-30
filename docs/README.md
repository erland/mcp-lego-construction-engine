# Dokumentation

Börja i [README](../README.md) för introduktion och lokal snabbstart.
Välj sedan endast det ämne som behövs. För arbete i koden, läs
[AGENTS.md](../AGENTS.md). Aktuell källkod, MCP-verktygens scheman och
kontraktstester är auktoritativa för implementation och exakta parametrar.

## Aktuell referens

| Dokument | Innehåll |
| --- | --- |
| [Delstöd och kopplingsmekanik](part-coverage.md) | Kategorier, kopplingsfamiljer och geometriska begränsningar. |
| [Täckningsanalys](coverage-analysis.md) | CLI, MCP, portal, Rebrickable CSV och identitetsevidens. |
| [Inventarium och delidentifiering](inventory.md) | Delurval, färglager, katalogfilter och import. |
| [Konstruktionsplanering](construction-planning.md) | Områden, reserverade volymer, delval och atomära byggmoment. |
| [Placeringssökning](placement-search.md) | Referensram, relativa villkor, symmetri och diagnostik. |
| [Visuell inspektion](visual-inspection.md) | Förhandsvisning av delar, kandidater och modeller. |
| [Modellredigering](model-editing.md) | Transformationer, byte, snap och korrigering. |
| [Delmodeller](submodels.md) | Separata utkast, gruppmontering och nästlade grupper. |
| [Approximativ referensgeometri](mold-build-inventory.md) | Fysisk identitet, proveniens och strikt läge. |
| [Driftsättning](deployment.md) | HTTPS, OAuth, PostgreSQL och Coolify. |
| [Webbportal](web-portal.md) | Modellhantering och 3D-visning. |
| [Testning](testing.md) | Exempelmodeller, regressioner och CI. |

## Utveckling

[Utvecklingsplan](development-plan.md) beskriver vägval och steg.
Aktuell arbetsstatus finns i [work-status.yaml](../.system-builder/work-status.yaml).
[Design: generell ledmodell](joint-model-design.md) är ett förslag; steg 1–5 är byggda.
[Design: testkör rörelser](motion-design.md): lösaren och Testkör i portalen (steg 1–3) är byggda, resten är förslag.

## Historiska ändrings- och verifieringsunderlag

Dokumenten nedan beskriver läget vid respektive ändring. Mätvärden,
begränsningar, nästa steg och CI-/deploystatus är historiska och kan ha
ersatts av senare implementationer. Använd aktuell referens ovan för
dagens beteende. I synnerhet skiljer sig exakt identitet, mekanisk
täckningsreferens och approximativ modellgeometri åt.

- [coverage-expected-families](coverage-expected-families.md)
- [coverage-gap-focus](coverage-gap-focus.md)
- [coverage-geometry-identity](coverage-geometry-identity.md)
- [coverage-mcp-validation](coverage-mcp-validation.md)
- [coverage-mold-reference](coverage-mold-reference.md)
- [coverage-named-identity](coverage-named-identity.md)
- [coverage-portal-validation](coverage-portal-validation.md)
- [coverage-rigid-categories](coverage-rigid-categories.md)
- [coverage-variant-identity](coverage-variant-identity.md)
- [coverage-wheel-identity](coverage-wheel-identity.md)
- [inverted-slope-sockets](inverted-slope-sockets.md)
- [minifig-body](minifig-body.md)
- [minifig-headwear](minifig-headwear.md)
- [rigid-assemblies](rigid-assemblies.md)
- [rebrickable-csv-validation](rebrickable-csv-validation.md)
- [rebrickable-import-repair](rebrickable-import-repair.md)
- [portal-form-repair](portal-form-repair.md)

## Underhåll

README är en kort introduktion, inte en fullständig verktygsreferens.
Uppdatera befintligt ämnesdokument före skapande av ett nytt.
Länka till primär dokumentation i stället för att kopiera kontrakt.
Behåll historiska verifieringsresultat som historik; skriv inte om dem
till påståenden om dagens täckning. Kontrollera relativa länkar vid flytt.
