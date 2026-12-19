# DEV-064 – lokal CSV-katalog

## Beslut och avgränsning

Rebrickables officiella bulkexport ersätter on-demand API-klienten i PR #65.
Setuppslag använder en indexerad SQLite-snapshot som importeras separat.
PostgreSQL, modellmutation, färgmedveten lagerimport och LDraw/FormBlocks
ändras inte. Samma Coverage Engine används. Ingen API-nyckel, API-fallback,
ny tjänst eller CI-jobb. Webbportal och MCP är nästa separata steg.

Katalogen importeras från de tolv komprimerade CSV-filerna eller hämtas
administrativt via officiell CDN, se README. Inga externa data checkas in.
Rebrickables [API-dokumentation](https://rebrickable.com/api/v3/docs/) hänvisar
bulkåtkomst till [CSV-exporten](https://rebrickable.com/downloads/).
Katalogen sparas i en enskild installations privata volym. Aktuell rätt
till vidarepublicering har inte verifierats; operatören ansvarar för villkoren.

## Lokal acceptans 2026-12-19

Alla tolv verkliga CSV-filer som användaren tillhandahöll importerades
utan fel. Importen validerade obligatoriska kolumner, ingående centrala
referenser samt SQLite-integritet. 65 118 delar, 28 950 set, 48 392
inventarier, 1 577 577 inventeringsrader, 76 kategorier. Databasen tog ca
70 MiB. LDraw-arkiv SHA-256
`5aa29ab0e89f8956922eb3ccee8bdc98b99c1b51f2766ca3419315b9ad210241`,
FormBlocks `792ae9e274b6dd62220626e7ab301c2a181bffb2`, samma som CI.

| Set | Antal exkl. reserv | Reserv | Entydig LDraw-identitet | Detekterade kopplingar | Känd identitet, ej tillåten kategori | Tvetydig | Okänd |
|---|---:|---:|---:|---:|---:|---:|---:|
| 60312-1 | 94 | 9 | 93 | 89 | 4 | 0 | 1 |
| 60383-1 | 95 | 6 | 85 | 79 | 6 | 4 | 6 |
| 31088-1 | 230 | 8 | 221 | 215 | 6 | 2 | 7 |

Antalen är fysiska inventarieenheter, inte unika deltyper. Alla tre
matchar angivet katalogantal utan reservdelar, inklusive minifigurdelar.
Reservantal kontrollerat både med och utan inkludering. Källkategoriernas
summering matchar respektive inventarium. Detekterad familj betyder inte
verifierad fullständig passning. CSV saknar API:ets explicita LDraw-ID:n.
Design-ID för exakt del/färg och lokala Rebrickable-nyckelord ger
källspårbara kandidater; tvetydiga och okända identifieringar kvarstår.
Relationstabellen används inte för att automatiskt byta form/tryck.

Reproducerbart med egna CSV-filer och CI:s LDraw/FormBlocks:
```bash
python -m lego_engine.rebrickable_catalog --source-dir /path/to/csv --database /tmp/catalog.sqlite3
python scripts/analyze-coverage.py --ldraw /path/to/ldraw --set 60312 --rebrickable-catalog /tmp/catalog.sqlite3
# Upprepa för 60383 och 31088; lägg till --include-spares vid behov.
LDRAW_ROOT=/path/to/ldraw PYTHONPATH=/path/to/formblocks/backend python -m unittest discover -s tests -p test_set_inventory.py -v
```

6 nya fokuserade syntetiska tester, 4 Coverage- och 3 identitetsregressioner
PASS lokalt. Livehämtning från CDN och full container/PostgreSQL/MCP-CI
återstår; ingen licens för redistribution påstås.

## Komplettering – deploy och webbuppdatering

Efter godkänd CI för den första CSV-implementationen (commit
`0f412ddc8e896df96ef03d7313003ed5a3753242`, körning 50481419971) ändrades
driftsättningen: automatisk initiering av saknad katalog i en bakgrundstråd,
ingen nedladdning för befintlig snapshot, samt autentiserad och CSRF-skyddad
manuell webbuppdatering med delad status. Ingen separat tjänst eller
schemaläggare. Samtidiga hämtningar avvisas, och webbservern tillåter en ny
uppdatering först fem minuter efter föregående försök.

Fyra fokuserade katalogtester (återanvändning, bakgrundsinitiering och
samtidig hämtning, lyckad respektive misslyckad uppdatering) samt ett HTTP-test för
autentisering, CSRF, origin och uppdateringsstart tillkom. Alla tio
katalogtester och fem lokalt körbara HTTP/autentiseringstester passerade.
Tre PostgreSQL-tester hoppades över lokalt. CI:s container-smoke stänger
av automatisk hämtning för att inte belasta Rebrickable. Full CI för
kompletteringen och verklig CDN-hämtning återstår.
