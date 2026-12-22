# Täckningsanalys och Rebrickable-katalog

### Part Coverage Analysis (lokal diagnostik)

`lego_engine.coverage.analyze_coverage` är en gemensam read-only analysfunktion
utan modell. Kör med samma PYTHONPATH som testsviten:

```bash
python scripts/analyze-coverage.py --ldraw /path/to/ldraw --inventory inventory.json
# Långkörning, manuellt (inte ordinarie CI):
python scripts/analyze-coverage.py --ldraw /path/to/ldraw --catalog > coverage.json
```

Inventariet är en JSON-lista, exempelvis
`[{"source":"ldraw","id":"3023","quantity":4}]`.
Källan är explicit (ldraw/design/element/bricklink/rebrickable); externa ID:n
gissas inte. Färg är valfri och påverkar inte täckning. Alias sammanförs,
kvantiteter summeras, nollposter utelämnas och oklara ID:n behålls separat.
Katalogläget omfattar alla kanoniska Part-poster, även kategorier som motorn
inte tillåter; alias, flyttade, föråldrade, tredjeparts- och färgposter räknas
inte som egna deltyper. Inventarieläget redovisar däremot explicit angivna
poster utanför katalogen. Inga delar utesluts från inventariet på grund av
saknat stöd.

Rapporten innehåller totalt och per kategori unika deltyper, antal,
statusräkning, detekterade och saknade förväntade kopplingsfamiljer samt
detaljer per del med ursprungliga ID:n. Statusarna är
`connections_detected`, `partial`, `no_supported_connections`,
`unsupported_category`, `unresolved_geometry`, `missing_ldraw_reference`,
`unknown_identity`, `ambiguous_identity` och `approximate_mold`. Detekterade familjer innebär
inte fullständigt mekaniskt stöd. Dessutom redovisas samma råstatusar i
fem grupper: `likely_supported` (minst en stödd familj, ingen känd brist),
`approximate` (relaterad gjutvariant med detekterade kopplingar),
`partial` (belagd saknad förväntad familj), `unsupported` (ingen stödd
familj detekterad eller ostödd kategori), `unknown` (identitet/geometri
oklar). `summary.support` och respektive kategori redovisar andel
sannolikt stödda fysiska bitar och grupperade deltyper, antal per grupp
och antal att undersöka. Tom nämnare ger null. Detta är en preliminär
indikator, inte en uppmätt sannolikhet eller bevis för komplett stöd.
Vid setanalys kan en direkt Rebrickable-gjutformsrelation (`M`) ge en
unik tillgänglig LDraw-referens när originalets geometri saknas.
Approximationen redovisas separat, med original-ID och evidens, och
inkluderas fortfarande bland bitar att undersöka. Den kombinerade andelen
visas separat. Ingen fysisk passform eller exakt identitet garanteras.
Modellbyggande kan separat välja approximativa referenser med
`allow_mold_references`. Se [gjutformsreferenser](coverage-mold-reference.md).
Analysen härleder automatiskt förväntade kopplingsfamiljer ur explicita
LDraw-primitiver (inklusive orientering och dimensioner) och smala,
namngivna familjer (t.ex. vanliga brickor/plattor och gångjärnshalvor).
Evidensen är oberoende av motorns detekterade kopplingar men härstammar
från samma LDraw-bibliotek. Inga delnummer undantas eller hårdkodas.
Förväntningarna är inte uttömmande; generisk geometri, sammansatta delar
och otydliga källbeskrivningar kan lämna brister oupptäckta.
`--expectations` kan dessutom ta en separat JSON-fil
med källbelagda förväntningar på familjer, t.ex.
`{"3004":{"connections":["top_stud","underside_stud_socket"],"source":"oberoende facit"}}`.
Manuella förväntningar kombineras med automatiska (union); evidensen
redovisas per familj och regelversionen i rapportens proveniens.
Saknade förväntade familjer redovisas, men även om samtliga hittas är
positioner, antal kopplingar och fysisk passning inte verifierade.
Inverterade slopes kan även få generellt härledda undersidesfästen i djupa
bottenkaviteter med stoppringar/ribbor, verifierade genom befintlig
placerings- och kollisionskontroll. Detta löser inte tvetydig gjutformsidentitet.
Stela minifigurhuvuden använder befintliga studkopplingar. Huvudbonader
med källbelagd nedåtgående studtub får det verkliga nedsänkta monteringsplanet
om instick, bärande ytor och radiell kontakt verifieras. Långa hjälmar som
kolliderar med valt huvud avvisas fortfarande. Uttryckligen angivna små
accessoarpinhål i huvudbonader redovisas som saknad kopplingsfamilj;
hals och stela sammansättningar hanteras genom de separata kroppsfamiljerna.
Ingen komplett förväntanskatalog levereras här. LDraws senaste
deluppdatering, FormBlocks-commit och elementmappningsversion redovisas.
Hela katalogen kan ta lång tid och använder tillfällig geometritypcache.
Webbportalen har länken **Täckningsanalys** från modellöversikten. Inloggade
användare kan analysera ett LEGO-set, ett eget JSON-inventarium eller hela
LDraw-katalogen. Välj omfattning, ange setnummer eller inventarium vid
behov och starta analysen. Kompletterande förväntningar kan anges som JSON
i samma format som CLI:n. Resultatet visar preliminär täckningsgrad och
**Bitar att undersöka** först (delvis, saknat och okänt stöd). Välj
**Alla bitar** för fullständig lista eller filtrera stödgrupp, råstatus
och kategori. Deltyper prioriteras efter belagd brist, ostödd och okänd
status, därefter antal. Rebrickable-kategorier sorteras efter antal
deltyper att undersöka; LDraw-kategorier redovisas separat. Kategorifilter
för Rebrickable visar endast kvantiteter från matchande källrader.
Exakta ID:n och kopplingsevidens finns i deldetaljer; lokal LDraw-bild
öppnas på begäran för delar med identifierad geometri, och käll-ID kan
länkas till Rebrickable utan serveranrop. CSV-export följer aktuellt
filter, JSON innehåller hela rapporten inklusive källmetadata.

Analysen körs i en separat bakgrundsprocess med egen temporär cache,
så att inga mekaniska kataloggenomgångar görs i vanliga webbanrop.
En aktiv analys per serverprocess, 30 minuters tidsgräns, max 32 MiB
per rapport och max tre senaste rapporter (en timmes livslängd, försvinner
vid serveromstart). Resultat och export är synliga enbart för den
inloggade användare som startade analysen; ladda om statussidan medan den
körs. Inventarium max 256 rader och totalt en miljon delar. Hela katalogen
kan ta lång tid: använd CLI om tids- eller storleksgränsen nås.
MCP erbjuder samma analysjobb genom två read-only-verktyg:
- `start_coverage_analysis(scope="set", set_number="60383")` (eller
  `scope="inventory"` med `inventory`, eller `scope="catalog"`).
- `get_coverage_analysis(analysis_id=..., view="summary")`: polla tills
  `state="complete"`. Summeringen innehåller stödandelar, upp till fem
  prioriterade bristkategorier och fem exakta källrader att undersöka.
  Välj `view="gaps"` för paginerade brister, `view="categories"` för
  prioriterade kategorier eller `view="parts"` för alla delar.
  Filtrera delrader med `support`, `status` och/eller exakt kategorinyckel från
  kategorivyn, exempelvis `Rebrickable: Plates`. Följ `next_offset` tills
  det är null; max 50 rader och cirka 32 KiB strukturerat JSON per sida.

MCP:s delrader visar varje ursprunglig inventarierad separat, med dess
exakta käll-ID, antal, eventuell kanonisk LDraw-identitet och status.
Summeringen räknar däremot grupperade deltyper; Rebrickable-kategorier
räknar källtyper. Vid ovanligt stor enskild evidens markeras
`evidence_omitted`; komplett rapport finns i portalens JSON-export eller CLI.
Samma ägare och serverprocess delar jobb mellan MCP och portalen.
`busy` betyder att en analys redan pågår; `not_found` täcker även utgångna
och andra användares rapporter. Inga modeller skapas eller ändras.

#### Analysera direkt från ett LEGO-setnummer

Setanalys använder en lokal, valfri SQLite-katalog importerad från de tolv
komprimerade [Rebrickable CSV-filerna](https://rebrickable.com/downloads/).
Ingen API-nyckel, inga nätanrop vid analys och inga nya beroenden.
Rebrickables rekommendation är att använda CSV-filerna vid bulkåtkomst
([API-dokumentation](https://rebrickable.com/api/v3/docs/)).

En administratör kan importera redan nedladdade filer eller hämta en ny
snapshot direkt från den officiella CDN:n:

```bash
python -m lego_engine.rebrickable_catalog --source-dir /path/to/csv --database /path/to/catalog.sqlite3
python -m lego_engine.rebrickable_catalog --download --database /path/to/catalog.sqlite3
python -m lego_engine.rebrickable_catalog --cached --database /path/to/catalog.sqlite3
python scripts/analyze-coverage.py --ldraw /path/to/ldraw --set 60383 --rebrickable-catalog /path/to/catalog.sqlite3
```

I Coolify hämtas och importeras katalogen automatiskt första gången
engine startar utan lokal snapshot. Hämtningen körs i bakgrunden och
blockerar inte modellbyggande eller MCP-servern. Vid senare deployments
återanvänds snapshot i den befintliga persistenta volymen
`engine-data:/data`. Ingen automatisk hämtning vid analys. Om
hämtningen misslyckas fortsätter servern att fungera; setanalys är
otillgänglig tills katalogen installerats. Nästa start försöker igen
om snapshot saknas, med sparade CSV-filer i första hand. Sätt `REBRICKABLE_AUTO_INIT=false` för installationer
som inte ska göra automatisk hämtning (t.ex. CI).

I den inloggade webbportalen finns länken **Rebrickable-katalog** från
modellöversikten. Där visas senaste importtid, eventuell pågående eller
misslyckad uppdatering och eventuella överhoppade rader per tabell.
**Uppdatera katalog** hämtar en ny komplett uppsättning i bakgrunden.
**Importera om sparade CSV-filer** kör endast validering/import av den
senaste kompletta nedladdningen, även efter en misslyckad import. Alla tillåtna webbkonton får uppdatera den gemensamma
installationskatalogen. En uppdatering eller import åt gången och fem minuters paus före en ny
nedladdning begränsar belastningen. Lokal omimport kräver ingen nedladdning. Ladda om statussidan för aktuellt läge.
Katalogen är fortfarande tillgänglig under uppdatering, och misslyckad import
ersätter inte föregående snapshot. Ingen periodisk hämtning som standard.

Alternativt kan administratören köra följande i engine-containerns terminal
(som containeranvändaren, inte root):

```bash
python -m lego_engine.rebrickable_catalog --download
```

Standarddatabas i containern är `/data/rebrickable/catalog.sqlite3`.
Lokalt kan `REBRICKABLE_CATALOG_PATH` eller CLI-argument användas.
De tolv råfilerna sparas tillsammans under `/data/rebrickable/csv-current/`
(en atomiskt publicerad kataloglänk), även om importen misslyckas.
En avbruten nedladdning ersätter inte tidigare sparade råfiler.
Efter en ny komplett nedladdning rensas föregående råfilsbatch.
Kör `python -m lego_engine.rebrickable_catalog --cached` i containern för
omimport utan nätanrop. Ingen Compose-ändring behövs.

Felaktiga enskilda rader (format, databasvillkor eller saknade referenser
i de validerade inventeringsrelationerna) hoppas över och redovisas per
tabell och feltyp med antal i loggen och snapshotens metadata.
Katalogen är användbar för övriga set; ett set eller en minifigur vars
valda inventarium identifierats som ofullständigt avvisas med diagnostik
vid setanalys. Om en kasserad rad saknar identifierbart inventarie-ID går
det inte att fastställa berört set; det globala antalet överhoppade rader
visas därför för även lyckade analyser. Saknad eller oläsbar fil,
inkompatibla kolumner eller helt oanvändbara kärntabeller stoppar
importen och den tidigare SQLite-snapshoten bevaras. Rapporten innehåller
importtid, filernas SHA-256, radantal och valda inventeringsversioner.

Kort setnummer normaliseras till `60383-1`; ange suffix för annan variant.
Senaste inventeringsversionen väljs per set/minifigur. Minifigurer och
innehåll i delset expanderas med antal; reservdelar exkluderas och redovisas
separat (ange `--include-spares` om de ska ingå). Färger räknas ihop för
mekanisk analys. Katalogens angivna antal redovisas separat från faktiskt
expanderade antal. Saknade inventarier, cykler och för stora resultat avvisas.

CSV-exporten saknar API:ets explicita LDraw-korsreferenser. Exakta lokala
Rebrickable-nyckelord och design-ID för exakt del och färg från elements.csv via befintlig
design-ID-resolver används som spårbar evidens. Identiska Rebrickable- och
LDraw-nummer räcker inte ensamma. Vid saknad exakt identitet får
setanalysen använda en mekanisk referens, med spårbar
`mechanical_reference`: samma nummer med matchande namnfamilj och
dimensioner för brickor, plattor och tiles; samma direkt native delnummer och
källbelagd namnsignatur för paneler, dörr-/fönsterramar, behållare med
lockhållare samt standardminifigurhuvuden med angiven studtyp; entydig direkt tryckrelation
(`P`) från part_relationships.csv till en identifierad grunddel; eller en
explicit LDraw-färgreferens med exakt en oförflyttad komponent.
Detta är inte exakt delidentitet, modellimport eller en visuell ersättning.
Tryckvarianter behåller egna käll-ID:n och separata delgrupper. Befintliga
tvetydigheter, gjutforms- och alternativa delrelationer löses inte genom
att välja en stödd geometri. När alla explicita gjutformsalternativ har
samma verifierade standardstudprofil och ytterdimensioner kan setanalysen
redovisa sannolikt mekaniskt stöd utan att välja någon exakt variant.
För standardminifigurens höft och ben kan ett källbelagt gemensamt design-ID
och en explicit färgsyskonreferens ge en modern stående mekanisk referens
i stället för en föråldrad färgreferens. Båda reglerna gäller endast
täckningsanalys; exakt modellimport och export förändras inte. Se
[variantidentifiering](coverage-variant-identity.md) och
[utökad namnidentifiering](coverage-named-identity.md).
Webb, MCP och exporter visar evidensen;
summeringen anger antal bitar bedömda via mekaniska referenser.
Rebrickable-kategorier redovisas separat (även vid okänd LDraw-identitet).
Detekterade kopplingar är inte bevis för full fysisk passning.

Data och databas distribueras inte i Git eller containerimage. Privat
installation ansvarar för att aktuell användning följer Rebrickables
villkor; rätt till vidarepublicering har inte fastställts. Övrig Coverage,
`--inventory`, modellbyggande och serverstart fungerar utan katalog.
Setanalys via webbportal och MCP kräver en tillgänglig snapshot.
