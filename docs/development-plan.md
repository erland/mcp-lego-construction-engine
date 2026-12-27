# Utvecklingsplan – effektivt LLM-stött modellbyggande

Beslutsunderlag 2026-12-18. CHANGE-serie efter DEV-053. Status och verifieringsbevis ägs av `.system-builder/work-status.yaml`; README beskriver levererad funktionalitet.

## Nuläge och målsättning

Byggexperimentet med 60312 visade att den befintliga geometriska motorn kan hantera ett brett urval av stud-, sidostud-, clip/bar- och hjulkopplingar. De många korrigeringarna berodde både på faktiska mekaniska begränsningar (åtgärdade genom DEV-047–053) och på felaktigt delval, orientering och sökfrågor från klienten. En begränsad sökning som returnerar noll kandidater är inte ett bevis för att ingen giltig placering finns. `engine.py` har en gräns på 256 kontrollerade poser och returnerar `complete`, `truncated_by`, `filtered_out` och `rejected`. Modellram, relativa krav, symmetri, förhandsvisningar, atomära transformationer med pivot och delbyte finns redan (DEV-028–032, 040–046, 047, 050–051).

Vid planeringstillfället är DEV-053 mergad i PR #55, commit e5a0f06460ef281801eb0fa435b37b8b1c0a4138, med godkänd main-CI 50370561458. Release v0.3.8 publicerades i körning 50370698024. En läsning från privat MCP bekräftade modellrevision 145, 88 monterade delar och 50943 vid LDraw [0,-48,-80], semantiskt [0,48,80], med verifierad studkontakt och överlappningskontroll. Detta är inte bevis för fullständig inventarieöverensstämmelse, monteringssekvens eller fysisk byggbarhet.

Målet är att klienten ska kunna bygga självständigt med färre felaktiga val och färre anrop. Bevara FormBlocks/LDraw, den gemensamma mekaniska validatorn, revisionskontroll, kontoägande, PostgreSQL, MPD-format och befintliga API-kontrakt där möjligt. Motorn ska inte tolka en byggbeskrivning eller själv bestämma modellens design. LLM väljer avsedd konstruktion och uttrycker funktionella/geometriska krav; motorn väljer vid begäran en lämplig tillgänglig del och löser dess placering, verifierar och förklarar. Renderer förblir separat.

### Styrande krav

- FR-01: Placering ska kunna uttryckas i modellram med hårda krav och mjuka rangordningsönskemål utan koordinatförväxling.
- FR-02: Ett begränsat inventarium ska stödja verifierade del-/färgkombinationer och tydliga katalogmotsvarigheter.
- FR-03: Klienten ska kunna bedöma och förklara ett monteringsförsök innan det sparas.
- FR-04: Flera delar och återanvändbara konstruktioner ska kunna hanteras som atomära byggmoment med bevarad byggordning; förhandsgranskning får inte ändra modellen.
- FR-05: Hela modellen ska kunna valideras och inventariet stämmas av med tydlig skillnad mellan godkänt, underkänt och ej verifierbart.
- FR-06: Klienten ska kunna efterfråga lämplig del **och** placering genom lager-, färg-, kategori-, kopplings-, dimensions- och placeringskrav utan att förväxla rangordning med verifiering. Exakt del-ID ska fortfarande kunna krävas (t.ex. PDF-byggbeskrivning).
- NFR-01: Ingen kringgång av kollisions-, kopplings-, lager-, revisions- eller åtkomstkontroller. Inga modellspecifika undantag.
- NFR-02: Begränsade sökningar och svar, deterministisk rangordning, explicit ofullständighet; inga nya obligatoriska externa runtime-tjänster.
- NFR-03: Befintliga modeller ska fortsätta att kunna läsas och modifieras; eventuella datamigreringar ska ha kompatibilitets- och persistensprov.
- NFR-04: Återanvänd befintlig CI och regressioner. Nya tester ska vara fokuserade och normalt rymmas i befintlig CI; praktiska långkörningar på begäran.

## Fas 1 – effektivare och säkrare modellbyggande

### DEV-054 – Entydig placeringssökning
- **Mål:** uppfylla FR-01, NFR-01/02.
- **Beroende:** DEV-053 och befintlig modellram/relativa krav.
- **Omfattning:** tydligare primärt semantiskt kontrakt (namngivna axlar eller tydligt avgränsade befintliga parametrar); bevara exakta LDraw-filter; skilj hårda krav från mjuka önskemål (centrering, område, längs/tvärs), prioritera relevanta poser före sökbudgeten. Redovisa filter, budget och resultatbegränsning utan att påstå total frånvaro av placering. Förtydliga `anchor_id` som faktisk instanskontakt, inte en deltyp. Uppdatera MCP-instruktionerna så klienten använder befintlig modellram och symmetristöd.
- **Berör:** mcp_server, engine, model_frame, placement_intent, relative_constraints; README.
- **Verifiering:** ekvivalenta LDraw/ramfrågor ger samma poser; oförenliga/okända parametrar avvisas tydligt; mjuka preferenser får aldrig åsidosätta hårda krav; budgetbegränsning är explicit även vid noll kandidater; riktad sökning hittar verifierad kandidat i ett fall där bred sökning begränsas; befintlig regression inklusive 50943 och negativt kollisionsfall.
- **Klart:** dokumenterat kontrakt, deterministiska prov, full relevant CI PASS.

### DEV-055 – Färgmedvetet inventarium
- **Mål:** FR-02, NFR-03.
- **Beroende:** DEV-054 (kan tekniskt genomföras självständigt).
- **Omfattning:** stöd lager per kanonisk del/färg, behåll gamla delbaserade lager som separat dokumenterad semantik. Lagerkrav i sökning, montering, par, byte och ångring; använda/återstående antal samt export/inspektion. Lagring och kompatibel läsning av tidigare snapshots.
- **Berör:** engine, MCP, PostgreSQL/snapshot, BOM och vid behov portal.
- **Verifiering:** fel färg eller otillräckligt antal avvisas; giltigt färgbyte hanterar nettolager; batch är atomär; alias dubbelräknas inte; befintliga modeller kan öppnas och ändras; omstart bevarar lager.
- **Klart:** schema, migration/kompatibilitet, dokumentation och CI PASS.

### DEV-056 – Identifiering av delar
- **Mål:** FR-02/03.
- **Beroende:** DEV-055, befintliga källgrundade alias.
- **Omfattning:** utred i liten skala tillförlitliga och tillåtna källor för Element ID (del + färg), Design ID, BrickLink/Rebrickable och LDraw. Versionshanterad lokal mappning där källan räcker; okända och tvetydiga ID:n rapporteras, aldrig gissas. Normalisera till lager med spårbarhet. Numrerad kompakt bildöversikt på ett begränsat antal katalogträffar från befintlig preview.
- **Berör:** mechanics/katalog, MCP, preview, ev. offline-import; ingen obligatorisk nätåtkomst vid byggande.
- **Verifiering:** kända och tvetydiga ID:n samt okända/ej stödda delar hanteras separat; samma fysiska variant räknas inte dubbelt; färg och antal bevaras; bildetiketter överensstämmer med metadata. Om källan inte räcker dokumenteras täckningsgap, ingen påhittad mappning.
- **Klart:** verifierad källgrund, inventarieimport för stödda ID:n, relevant CI PASS.

### DEV-057 – Placeringsdiagnostik
- **Mål:** FR-03.
- **Beroende:** DEV-054.
- **Omfattning:** read-only förklaring av en angiven pose, även ogiltig. Återanvänd samma validator som commit. Redovisa matchande kopplingar, instans-ID, kollisionspar och verifierbar geometrisk evidens, okänd metadata samt varför filter/budget uteslöt resultat. Förslag på närliggande godkänd pose där sökningen tillåter det; inte automatisk ändring. Skilj faktisk kollision från okänd verifierbarhet.
- **Berör:** mechanics, engine, MCP; ev. strukturerade diagnostiktyper.
- **Verifiering:** giltig pose, real kollision, saknad kontakt, okänd metadata, filter och sökbudget; dry-run ändrar inte revision/lager; diagnostik och faktiska commitbeslut är konsistenta.
- **Klart:** dokumenterad API-diagnostik och CI PASS.

### DEV-058 – Förbättrad visuell återkoppling
- **Mål:** FR-03, NFR-02.
- **Beroende:** DEV-057 (diagnostiska markeringar).
- **Omfattning:** utöka preview_model/placements/part med begränsade flervyer, fokusområde, valda/nytillkomna instanser, valfri dold skymmande geometri och kända fästpunkter; förhandsvisa transformationer utan commit. Transparenta material återges så långt preview-formatet tillåter. Kompakt instans-/områdesfiltrerad inspektion och valfri bild/ändringssammanfattning vid mutation. Behåll storleks- och åtkomstbegränsningar.
- **Berör:** preview, part_preview, engine, MCP.
- **Verifiering:** numrerade markeringar matchar instans-ID; dolda delar påverkar inte validering; korrekt revision/åtkomst; förhandsvisning muterar inte; transformerade alternativ är samma poser som validerats; bildstorlek och svar begränsade.
- **Klart:** relevanta bild- och MCP-regressioner PASS. Kör en tidig praktisk nyttokontroll av fas 1 med ett nytt byggförsök i separat modell, mät antal anrop, korrigeringar och fel; avgör om fas 2 behöver justeras innan den startar.

## Fas 2 – konstruktioner och samlad verifiering

### DEV-059 – Prioriterad serie: atomära byggsteg och kombinerat del-/placeringsval

Beslut 2026-12-20: byggförsöken visar större förväntad nytta av högre
abstraktionsnivå än fortsatt generell katalogbreddning eller REF-005–007.
DEV-059A–D prioriteras nu; övriga planerade arbeten pausas men tas inte bort.
DEV-058:s implementerade bildstöd räcker som första beroende; praktisk
nyttokontroll kvarstår och ska ingå i DEV-059D. LLM tolkar PDF/text och planerar,
motorn löser avgränsade geometriska problem med inventariet som facit.
Ingen LLM, generell konstruktionsplanerare eller obunden kombinatorisk sökning i motorn.

#### DEV-059A – Atomärt konkret byggmoment

- **Mål:** FR-04, NFR-01–04. **Beroende:** REF-004 och befintligt modell-, lager- och mekanikstöd.
- **Omfattning:** `build_step` med 1–16 explicit valda delar/färger och exakta poser, modellram eller rå LDraw, valfri kontakt till monterad instans eller tidigare lokal ref. En tom modell börjar med ordinarie seed vid rått origo/identitet. Provkörning som standard, temporärt spatialindex, lagerförbrukning per del/färg, samma slutposevalidator, hela steget committas en gång eller aldrig. Stabil gruppidentitet i snapshot, undo och MPD STEP, även vid kopiering och monterade delmodeller. Inga ändringar av befintliga verktygsbeteenden för äldre modeller.
- **Avgränsning:** ingen automatisk sökning, snap eller visuell bild av obekräftat steg i A; returnera exakta poser/lokala referenser och kompakt feldiagnos. Förhandsvisa faktisk monterad revision via befintligt preview_model.
- **Berör:** build_steps, engine, model_state, submodels/export, MCP, README.
- **Verifiering:** positivt flerbitssteg, intern kontakt, färg/lager, fel i senare del, kollision, oförändrade kandidater vid dry-run/fel, stale revision, ägarisolering, kopia, edit och undo, PostgreSQL-omstart, MPD-grupp och äldre export.
- **Klart:** full CI PASS; en revision per steg; inga delvisa ändringar.

#### DEV-059B – Kombinerat del- och placeringsval för en avsikt

- **Mål:** FR-06, NFR-01/02. **Beroende:** A för gemensam framtida commit, befintliga list_parts och find_placements.
- **Omfattning:** nytt read-only sökverktyg som väljer kandidater ur modellens tillgängliga lager (eller avgränsad katalogfråga vid obegränsat lager) efter del/färg, kategori, dimensioner och kopplingsegenskaper, och prövar geometriska placeringskrav i modellram. Återanvänd samma katalogfilter, deterministisk ranking och slutposevalidator. Returnera få användbara del+färg+pose-alternativ, avvisningsorsaker och global budgetmetadata. Kandidater ska kunna tillämpas med befintligt add_part eller exakt byggsteg; bind till revision och kontrollera lager igen vid commit.
- **Riskkontroll:** gemensam gräns för genomgångna delar, förslag och mekaniska kontroller (inte full budget per del); skilj ofullständig sökning från säker avsaknad av match. Ingen automatisk färg- eller gjutvariant utan tillåtet lager.
- **Verifiering:** korrekt val bland delar, otillräckligt färglager, geometriskt olämplig men katalogmässigt korrekt del, korrekt ankarkontakt, deterministisk ordning, budget och no-match, isolering och oförändrad modell. Jämför med separat list_parts/find_placements på samma kandidater.
- **Klart:** full CI PASS och ett användbart färre-anropsscenario.

**Implementerat i B:** `find_construction_options` med strukturerade
del- och placeringskrav, färgkorrekt lagerval, gemensam deterministisk
rangordning och samma placeringsvalidator. Standardbudget 12 del-/färgrader,
1 024 råa katalograder, 8 192 poseförslag och 256 mekaniska kontroller
(max 24/4 096/16 384/256); resterande budget fördelas över återstående
rader. Dessa är operationsgränser, inte en tidsgräns. Bara returnerade
placerings-ID:n läggs till i befintlig revisionsbunden kandidatcache;
ingen mutation av byggmodell eller lager. Begränsningar redovisas
separat från utebliven match. Exakta poser fungerar även i A:s
`build_step`. Flerdelsalternativ och backtracking hör till C.

#### DEV-059C – Bunden sökning inom atomärt byggmoment

- **Mål:** FR-04/06. **Beroende:** A/B.
- **Omfattning:** låt klienten kombinera exakta poser, kända del-ID:n med relativa placeringskrav och avgränsade delalternativ i steget. Liten begränsad sekventiell sökning med kontrollerad backtracking över lokala ankare och lager, temporärt index per prövad gren; kompakt alternativsammanfattning, förhandsvisning av validerat steg, explicit commit med ny verifiering. Ingen global optimering av hela modellen; säker avbruten/ofullständig diagnos.
- **Verifiering:** ett steg med alternativa val där första lokala lösningen blockerar nästa; positivt och negativt fall med övergripande budget, intern referens, lager, collision_unknown, stale revision och deterministisk ranking.
- **Klart:** full CI PASS; inga delvisa commits ens när sökningen avbryts.

**Senare ändrat:** stegsökningen (`find_build_steps`, `preview_build_steps` och motorkoden bakom) är borttagen (`build_step` med `on` och `steps` ersätter den); texten nedan beskriver den ursprungliga leveransen.

**Implementerat i C:** `find_build_steps` söker 1–8 ordnade,
blandade exakta/sökta delar med tidigare lokala ankare och
relativa referenser. Privat temporärt index/lager per gren, samma
katalog- och slutposevalidatorer; deterministisk djupet-först-sökning
över lokalt rankade kandidater med gemensam budget, konservativ
begränsningsdiagnos och högst fyra kompletta exakta steg.
`preview_build_steps` återvaliderar exakta steg för gemensam
bildjämförelse, `build_step` återvaliderar och committar vid samma
revision. Ingen ny persistent kandidattabell eller alternativ
mekanisk validator. Gränser är operationsantal, inte tidsgräns.
Ingen fysisk monteringsväg, fri text/PDF-tolkning eller global
optimering; praktisk nyttokontroll hör till D.

#### DEV-059D – Praktisk nyttokontroll

- **Mål:** mät nyttan för Direct Mode, PDF-bygge och originalmodell från text. **Beroende:** A–C.
- **Omfattning:** jämför samma små representativa byggmoment med gamla singelverktyg respektive nya verktyg. Mät antal MCP-anrop, färdigställda delar/steg, sökbudget och manuella korrigeringar; granska MPD. Utvärdera faktisk klientexponering och bildnytta. Redovisa rapporterade, inte uppskattade, förbättringar.
- **Klart:** evidens och beslut om nästa arbete (DEV-060/061, REF-005–007 eller identifierad blockerande brist). Fysisk monteringsväg och hållfasthet är inte verifierad utan separat acceptans.

### DEV-060 – Delmodeller och upprepade konstruktioner
- **Mål:** FR-04. **Beroende:** DEV-059.
- **Omfattning:** pröva återanvändbar grupp med lokal referensram, gemensam stel transform, verifierad infästning mot huvudmodell och flera exemplar med individuellt lager. Återanvänd byggsteg och validator; inga flexibla eller dynamiska grupper. MPD ska bevara hierarki där det behövs.
- **Berör:** engine, gruppdata, MCP, export, preview, snapshot.
- **Verifiering:** bygg grupp separat, montera två exemplar, avvisa verklig gruppkollision och lagerbrist atomärt; korrekt orientering, omstart, undo och MPD i Renderer.
- **Klart:** fokuserad gruppfunktion, CI PASS. Om omfattningen växer delas leveransen innan implementation, inte genom modellspecifik kod.

### DEV-061 – Samlad modellvalidering
- **Mål:** FR-05. **Beroende:** DEV-059/060 (eller tidigare om nyttokontrollen motiverar det).
- **Omfattning:** read-only validering från aktuella poser, oberoende av cachade resultat; kopplingsgraf och frånkopplade komponenter, kollisioner, lager och kataloggap, byggordning där verifierbar. Tydliga separata resultat för okänt, fel och godkänt; fysisk stabilitet och monteringsväg påstås inte utan bevis.
- **Berör:** mechanics, engine, MCP, rapport.
- **Verifiering:** grundfall, negativt kollisionsfall, frånkopplad del, fel lager och okänd metadata; deterministisk rapport utan mutation; verifierad export.
- **Klart:** samlad rapport och CI PASS.

### DEV-068 – Konstruktionsområden och reserverade volymer

- **Beslut:** prioriterat av användaren efter DEV-059C. **Mål:** FR-04/06,
  stöd för härledda konstruktionskrav i originalmodeller. **Beroende:** A–C
  och semantisk modellram.
- **Omfattning:** modellbunden rumslig policy i semantiska LDU:
  valfri omslutande box, upp till 32 reserverade boxar och 32 namngivna
  riktade byggområden. Globala krav för all montering och geometrisk
  förändring; namngivet område per sökt eller exakt individuell placering.
  Samma konservativa transformerade LDraw-bounds och befintlig mekanik,
  ingen ny mekanisk grundmotor. Befintliga snapshots kompletteras valfritt,
  ingen migrering. Revision/ägarisolering; policybyte valideras mot samtliga
  monterade delar och avvisas atomärt vid avvikelse; rensa före rambyte.
  Avgränsade sökbudgetar och tydligt skilda rumsliga avvisningsorsaker.
- **Avgränsning:** axeljusterade boxar, inte exakta negativa solidvolymer,
  fysisk stabilitet, monteringsväg, generell spatial planering eller
  obligatoriskt permanent medlemskap i riktade områden. Visualisering
  och samlad modellvalidering följer i senare steg.
- **Verifiering:** giltig/ogiltig policy, gränskontakt, okända bounds,
  full delvolym i stället för origin, reservation och namngiven region,
  singel/kombo/atomärt steg, seed, spegelpar, delmodell, edit, lager,
  stale revision, ägarisolering, kopia och PostgreSQL-omstart.
- **Klart:** full CI PASS, äldre modell/export oförändrad.
  Därefter DEV-059D och DEV-061 (samlad modellvalidering).

## Fas 3 – praktisk nyttovalidering

### DEV-062 – Självständigt modellbyggande
- **Mål:** verifiera faktisk nytta och avsluta eller omprioritera serien. **Beroende:** relevanta tidigare steg.
- **Omfattning:** byggtest med ett referensfall i samma komplexitetsklass som 60312 utifrån tillhandahållet facit/inventarium; en originalbil med samma lager och ett oberoende fall med andra kopplingstyper. Använd separata modeller och befintlig MCP, inte specialprogrammering eller fördefinierade poser som lösning. Använd 60312-erfarenheter som regressionsevidens där tillåtet; håll mekaniska regressionsfall små och generella.
- **Verifiering:** registrera genomförda byggmoment, korrekt inventarium, manuella korrigeringar, sökbegränsningar, MCP-anrop, tidsåtgång och tokenförbrukning där mätbar; redovisa baseline och versioner. Målsättning inga felaktiga del-/färgkombinationer i strikt lager och inga kringgångar av validatorn; färre anrop och korrigeringar än uppmätt baseline. Om baseline saknas redovisas detta, inte påhittad förbättringsprocent. Mekanisk verifiering är inte fysisk byggtest.
- **Klart:** evidensrapport, reproducerbara relevanta regressioner och beslut om fortsättning; praktiska acceptansbrister förblir öppna.

### DEV-069 – LEGO-element-ID från lokal Rebrickable-katalog

- **Mål:** kunna läsa inventarielistan i officiella PDF-instruktioner
  utan separat manuellt element- och färguppslag.
- **Omfattning:** komplettera befintliga `resolve_inventory` med batchuppslag
  i lokal CSV-snapshot, entydig källidentitet och LDraw-färgöversättning,
  bibehållen kuraterad fallback, explicit opt-in för befintligt gjutformsstöd,
  detaljerad diagnostik vid saknad/tvetydig identitet eller färg.
- **Verifiering:** syntetisk importerad CSV, verklig 60383-inventering,
  negativt fall, äldre statisk mapping, MCP och regression. Ingen ny
  API-integration, ingen förändring av strikt lagerimport eller mekanik.
- **Nästa möjliga steg:** direkt setbaserad lagerinitiering från lokal
  katalog med motsvarande spårbarhet, utan mellanliggande PDF-element-ID.

### DEV-070 – Direkt setinventarium och gemensamt kataloguppslag

- **Mål:** initiera strikt färgspecifikt lager från setnummer utan att
  LLM behöver kopiera PDF-elementnummer eller tillämpa färgkonverteringar.
- **Omfattning:** bevara antal per del/färg vid befintlig sethämtning;
  alternativt `set_number` i `resolve_inventory`, med val av reservdelar.
  Samma CSV-kandidat- och färgregler för element och set. Coverage för
  explicita element-ID:n använder samma CSV-belägg; set-Coverage behåller
  sin aggregerade och preliminära diagnostik. Ingen modellmutation vid uppslag.
  Behåll kuraterad offline-fallback: alla 11 poster matchar i verklig CSV,
  men katalogen är valfri och helt offline uppslag har tidigare utlovats.
- **Verifiering:** antal/färg, delset, minifigurer, reservdelar, kanoniska
  alias, osäkra identiteter, opt-in gjutform, äldre manuella rader,
  element-Coverage och MCP skapa-modell. Verkliga 60383 och 60312.
- **Avgränsning:** ingen automatisk partiell lagerimport, inga nya
  mekaniska regler, ingen ny MCP-verktygstyp eller API-integration.

### DEV-071 – Approximativ geometri inom samma Rebrickable-designfamilj

- **Mål:** stödja setlager där flera design-ID tillhör samma Rebrickable-del
  men en eller flera designreferenser saknas i LDraw.
- **Omfattning:** återanvänd opt-in `allow_mold_references` och modellbundna
  geometrireferenser. Kräv minst en saknad design och en unik, direkt namngiven
  kanonisk LDraw-del som stöds av samtliga tillgängliga designreferenser
  över alla färger. Bevara originalidentitet, färg, antal, källbelägg och
  approximativ status; separat servervalidering vid modellskapande.
- **Verifiering:** strikt läge, opt-in, färgspecifika luckor, konflikt mellan
  geometrier även över färger, avsaknad av native-identitet, modellskapande,
  placering och export samt regressionskontroll av 60383 och 60312.
- **Avgränsning:** ingen automatisk dekor-/printsubstitution, ingen uppluckring
  av mekanik eller strikt inventarium; set-Coverage behåller preliminär
  geometrianalys. Fysiskt identiska gjutformer påstås inte.

### DEV-072 – Byggreferenser för tryckta och dekorerade delar

- **Mål:** använd tillgänglig otryckt LDraw-grundgeometri för saknade
  tryckvarianter med direkt, entydig Rebrickable P-relation.
- **Omfattning:** befintligt opt-in `allow_mold_references`, explicit
  dekorbortfall och originalets lageridentitet. Kräv saknad egen geometri,
  entydiga grunddelsreferenser (alla färger), inga kedjor eller konflikter.
  Servern validerar på nytt och lagrar proveniens. MPD markerar P separat.
- **Verifiering:** strikt/opt-in, set-, element- och manuella rader,
  konflikt, kedja, exakt källidentitet, färglager, placering och export
  efter återläsning. Verkliga set 60383/60312.
- **Avgränsning:** ingen rekonstruktion av dekoren, ingen garanti om
  mekanisk identitet, inga ändringar i Coverage-presentationen.

### DEV-073 – Äldre designreferenser och verifierbara gjutvarianter

- **Mål:** lös oidentifierade CSV-rader där äldre LDraw-alias hänvisar
  till en annan gjutvariant trots att direkt namngiven native del finns.
- **Omfattning:** opt-in för matchande explicita variantprofiler inom
  minifigurhuvuden, paneler med angiven väggtjocklek och plattor med
  horisontella clips. Varje motstridig referens måste vara alias/flyttat
  nummer och styrkas av en direkt M-relation till samma kategori samt
  skild variantprofil. Regeln återanvänds för P-föräldrar.
- **Verifiering:** strikt och opt-in, set/element, CSV-källbelägg,
  negativ direkt native-konflikt, M-relation saknas, felaktig variant,
  explicit Rebrickable-konflikt, modellskapande och export.
  Kontroll av 60383/60312 med verklig katalog.
- **Avgränsning:** ändra inte redan lösta rader, globalt LDraw-alias,
  Coverage, mekaniska regler eller strikt identitetsupplösning.

### DEV-074 – Modellbundna färgspecifika rigida sammansättningar

- **Mål:** återanvänd stödd modern rigid geometri för äldre fysiska
  färg-shortcuts med bevarad lageridentitet och fysisk färg.
- **Omfattning:** opt-in för entydigt belagda ratt-/stativassemblies
  med fast rattfärg samt stående enfärgade minifigurhöfter och ben,
  med explicit färgsyskonbelägg. Kräv komplett källgeometri,
  kända komponentfärger och exponerat monteringsstöd. Validera
  färgkonflikt både vid inventarieupplösning och modellskapande.
- **Verifiering:** strikt och opt-in, set/element/manuella källrader,
  färgkonflikt, motstridiga design-ID:n, saknat färgsyskon,
  verklig placering och export samt katalogkontroll av 60383/60312.
- **Avgränsning:** ingen global aliasändring, ingen ny mekanik,
  ingen artikulation, inte flerfärgade ben, tryckt torso eller snöre.

### DEV-075 – Byggbart ändligt lager som standard

- **Mål:** påbörja byggande med verifierat eller belagt approximativt lager även
  när några delar saknas, utan att klienten behöver konstruera ett eget lager.
- **Omfattning:** båda flaggorna i resolve_inventory har standard true;
  complete behåller sin betydelse, ready_to_create styr byggbarhet och
  omitted_rows/inventory_summary visar omfattningen. create_model tillåter
  belagda referenser som standard vid ändligt färglager.
- **Verifiering:** strikt och partiellt läge, tomt lager, dubletter, versionskonflikt,
  MCP-schema och direkt modellskapande samt verkliga set 60383/60312.
- **Avgränsning:** ingen obegränsad fallback, ingen ny mekanik eller ändring
  av Coverage. Klienter som kräver complete måste använda ready_to_create.

### DEV-076 – Flexibel och självkorrigerande placeringssökning

- **Mål:** bygg från visuellt uppskattade placeringar utan att klienten behöver
  härleda delens monteringshöjd eller använda en tidigare byggd modell.
- **Omfattning:** glesa originfilter med null-axlar, mjukt önskat delorigo
  i rå- eller ramkoordinater i enkel-, delval- och byggstegssökning.
  Avslutad tom exakt enkelsökning ger separat budgeterade råd inom en
  konfigurerbar radie, utan monterings-ID.
- **Verifiering:** 65202 med 71752, 2412b och två 3710 utan angivna höjder,
  exakt felhöjd med förslag, strikt avstängning, hårda gränser, ram,
  MCP-schema och atomärt byggsteg.
- **Avgränsning:** ingen mekanikändring, inga automatiska korrektioner i
  commit, ingen lättnad av ankare, rotationer, lager eller reserverade volymer.
  Ingen automatisk extra sökning per nod i gemensamt budgeterad sökning.

### DEV-077 – Tydligt MCP-kontrakt för preview-bildblock

- **Mål:** undvika att klienten missar bilder trots lyckat serveranrop.
- **Omfattning:** samma standardiserade text- och PNG-block som tidigare,
  explicit image_count och image_mime_type i all preview-metadata,
  samt verktygs- och serverinstruktioner om content/content_items.
- **Verifiering:** antal och typ av faktiska MCP-block för noll/en/två
  bilder, PNG-avkodning och bildstorlek, oförändrad modell,
  åtkomstkontroll över HTTP och befintliga preview-regressioner.
- **Avgränsning:** ingen alternativ bildtransport, ingen duplicerad base64
  eller förändring av renderingen; klientens tillgång till bilder måste
  fortfarande bedömas separat.

### DEV-078 – Centrerad rotation och närliggande korrigeringar

- **Mål:** vrida en monterad bit om dess geometriska centrum, inte ett
  potentiellt förskjutet LDraw-origo, och underlätta korrigeringar när
  den roterade posen inte kan monteras.
- **Omfattning:** automatisk lokal bounds-pivot för enskilda delar,
  även för förhandsvisning, med explicit pivot som tidigare. Redovisa
  pivotens position före/efter rotation. Vid misslyckad ren rotation
  erbjud verifierade närliggande alternativ även på horisontella axlar
  inom 20 LDU; replay med exakt pivot och förskjutning. Explicit snap
  tillåter automatisk korrigering på valda axlar.
- **Verifiering:** 6215 med förskjutet origo, 180° och återrotation,
  förhandsvisning, horisontella och vertikala korrigeringar, likvärdiga
  alternativ, explicit pivot och oförändrat lager och revision vid dry-run.
- **Avgränsning:** ingen ändring av delmodellspivot eller validerare;
  asymmetriska delar kan behöva snap eller explicit kopplingscentrum.
  Ingen automatisk flytt av annan del eller dold förflyttning.

### DEV-079 – Centrerad rigid delmodellskorrigering

- **Mål:** samma rotationsprincip och hjälp med monteringsavvikelser som
  DEV-078, med hela den valda delmodellen inklusive dess undergrupper.
- **Omfattning:** gemensam geometrisk bounds-pivot, explicit pivot fortsatt
  möjlig; kopplingsbaserade förslag och opt-in snap som endast translaterar
  hela gruppen, med fast orientering. Exakta återspelbara transformobjekt
  och samma mekaniska validator i både förhandsvisning och commit.
- **Verifiering:** nästlad 180°-rotation med oförändrad utbredning,
  relativa poser och lager; 90° med likvärdiga alternativ; horisontell
  och vertikal snap, budgetstopp, beroende delar, preview och undo.
- **Avgränsning:** ingen individuell korrigering, ändring av källutkast,
  lager eller grupptillhörighet; begränsad kopplingsbaserad sökning
  (4096 förslag, 64 slutposer), ingen commit vid ofullständighet.

### DEV-080 – Upphöjda undersidesfästen på konsoler

- **Mål:** komplettera delvis identifierade konsoler där en låg och en
  hög monteringsyta har separata undersidesfästen.
- **Omfattning:** inom kategorin Bracket används verifierade toppstuds
  som kandidater en platta under sin egen monteringsyta. Endast
  verkligt försänkta platser med stöd från hela LDraw-meshen (fri
  insticksvolym, tak, anläggningsyta och omslutande väggkontakt) godtas.
  Återanvänd samma geometriprov som för försänkta slopes. Befintliga
  native- och boxprofiler bevaras; ingen partspecifik implementation.
- **Verifiering:** 33 nya fästen hos tio katalogdeltyper i aktuell
  LDraw-version, mekanisk verifiering per fäste, 73562 med 0°/180°
  samt 18671/5712 med stöd på två nivåer; MCP-preview, sökning,
  diagnos, commit och negativa kollisions-/höjdprov.
- **Avgränsning:** standardplattans höjd och kända toppstuds inom
  Bracket, inte en komplett detektor för godtycklig undersidesgeometri.
  Ingen ändring av solidkollisionsregler; 73562:s nederdel kan fortsatt
  avvisas vid andra stödgeometrier.

### DEV-081 – Undersidesfästen på rundade plates, tiles och bricks samt omvänd studmontering

- **Mål:** möjliggör stapling av 18980 och komplettera ofullständiga
  undersidesprofiler generellt, utan delnummerregler.
- **Omfattning:** Plate med verkliga toppstuds får kandidater vid
  standardplatthöjd på lägsta monteringsplanet. Runda/rundade/kurvade
  Tile får saknade rutnätspositioner prövade även vid native-fästen.
  Återanvänd samma geometriprov och behåll native- och tubfästen.
  Brick med standardhöjd använder tre djupsnitt, omslutande grepp,
  anläggningsyta och fri insticksvolym; native-grid med små numeriska
  avvikelser korrigeras till verifierat toppstudsrutnät. Passiv
  tangentkontakt utan grepp får endast förfina footprint-blockering
  efter godkänd solidkontroll och räknas inte som fäste.
  Sökning och exakt studvalidering stöder båda byggordningarna; vanliga
  förslag rankas först om inte positionspreferenser anger annat.
  Befintliga toppregions- och sidokrav gäller fortsatt.
- **Verifiering:** 30 kompletterade säten individuellt monterade på
  åtta LDraw-deltyper; tre staplade 18980 med tio kontakter i varje
  skarv; MCP-preview, exakt diagnos, sökning och commit. Negativa
  hörn-, hål- och höjdprov samt oförändrade native-profiler.
  Tio brick-typer staplas i båda riktningarna, passiva öppningar får
  inga falska kontakter, 18980:s fem rörfästen provas med 1×3, 1×4,
  och 1×5 i båda byggordningarna. MCP-test verifierar omvänd montering,
  top-region/side-only-grindar, upptagna fästen och standardrangordning.
- **Avgränsning:** standardplatthöjd och standardklosshöjd och känd toppstudsgeometri
  respektive helt nominellt rutnät för tiles, inte godtyckliga höjder,
  offsetpositioner eller fysisk passformsprovning. Ingen förändring
  av solidkollisionsvalidering eller MCP-verktygens parametrar.

### DEV-082 – Exakt frigång för facetterade studs

- **Mål:** avhjälp falska footprint-blockeringar vid rundade vindrutor
  som 18973 utan att sänka solidkollisionskraven.
- **Omfattning:** efter godkänd solidkontroll och avvisat cylinderprov
  krävs en entydigt identifierad native LDraw-stud med rigid källpose,
  fullständiga meshar och normal undersidesnivå. Prova receivertrianglar
  mot den verkliga 16-sidiga öppna studvolymen med 0,002 LDU tolerans
  för källavrundning; behåll samma socket- och kontaktkrav. Ingen
  kategorispecifik profil, ny socket eller ändring av MCP-kontraktet.
- **Verifiering:** 18973 och sex ytterligare vindrutevarianter;
  sex i båda byggordningarna, sökning, diagnos, commit, ockupation
  och negativa prov på vriden stud, tunna inträngande väggar,
  förskjutning och okänd geometri. MCP-regression för 18973 och
  lokal återgivning av den rapporterade bilens exakta slutpose.
- **Avgränsning:** standardprimitiver och normalt undersidesplan,
  inte generell meshkollision eller monteringsväg. 41883:s omvända
  snappning är en separat lucka. Fysisk passform och liveacceptans återstår.

## Avgränsning och arbetsform

Ingen ny mekanisk grundmotor, AI-planerare, editor, grafdatabas, obligatorisk katalogtjänst eller modellspecifikt undantag. Vid faktisk mekanisk lucka isoleras en generell positiv/negativ regression först. Håll varje steg en verifierbar leverans. Respektera tidigare pilotgrind DEV-003: publicering och privat MCP-åtkomst är observerade, men eventuell kvarstående manuell Google-inloggning och identifiering av faktiskt pullad image är en separat operativ acceptans, inte ett krav för dokumentationsändringen eller lokal CHANGE-utveckling. Kontrollera dessa före eventuell pilot-slutmarkering.

Aktuell rekommenderad implementation: REF-008 efter DEV-082, därefter REF-009; sedan utvärdera tryckta/flerfärgade torsoassemblies och separata flexibla delar samt DEV-059D och DEV-061. Starta inte nästa delsteg förrän föregående är verifierat eller uttryckligen avgränsat.

## Separat förändringsserie – Part Coverage Analysis

Målet är bredare katalogstöd, inte specialkod för enskilda set. Coverage är
read-only diagnostik i befintlig backend. Statistik ska skilja på
katalogidentitet, geometrisk tillgång, detekterade mekaniska gränssnitt och
oberoende verifierad fullständighet. Färg påverkar inte mekanisk täckning;
antal och unika kanoniska deltyper redovisas separat. Kategorier utanför
motorns tillåtna katalog ska inte försvinna ur nämnaren.

- **DEV-063 – Gemensam analysfunktion:** explicit inventarium och hela
  kanoniska LDraw-delkatalogen, aggregering per delkategori/status/kopplingsfamilj,
  detaljer och källspårbarhet, manuell CLI. Använd befintlig identitetsmatchning
  och mekanik. Ingen modellmutation, inga extra runtime-beroenden. Fullt
  mekaniskt stöd får inte påstås från enbart detekterade familjer; delvis stöd
  kräver oberoende förväntningar. Fokuserade regressionsprov och befintlig CI.
- **DEV-064 – Setinventering:** valfri lokal CSV-snapshot från Rebrickables bulkexport,
  SQLite-import och atomisk uppdatering, inventeringsversioner, minifigurer,
  delset, reservdelar och explicit källidentitet. Återanvänd samma Coverage;
  inga API-anrop eller nycklar vid uppslag. Exakta LDraw-nyckelord och
  dokumenterade design-ID används, osäkerhet bevaras. Katalogen paketeras
  inte; installationen ansvarar för användningsvillkor. Initiera saknad
  snapshot i bakgrunden vid deploy; återanvänd befintlig katalog.
  Autentiserad katalogstatus och manuell, begränsad bakgrundsuppdatering
  från portalen. Misslyckad hämtning blockerar inte servern.
- **DEV-065 – Coverage i portalen:** autentiserad analys av set/inventarium
  eller katalog, status- och kategorifilter, detaljer och CSV/JSON-export.
  Begränsa resursåtgång: separat bakgrundsprocess, en aktiv analys per
  serverprocess, tidsgräns och begränsat kortlivat ägarbundet resultat.
  Undvik full kataloggenomgång i vanliga webbanrop. JSON hela rapporten,
  CSV filtrerade delrader. Inga nya mekaniska regler.
- **DEV-066 – MCP:** tunt read-only gränssnitt till samma analys, kompakt
  summering, paginerade kategorier och exakta källrader, statusfilter och
  explicita begränsningar. Samma ägarbundna bakgrundsjobb som portalen;
  inga nya mekaniska regler eller nätanrop.
- **REPAIR-REBRICKABLE-IMPORT:** spara komplett råfilsbatch även efter
  misslyckad import, explicit lokal omimport, radvis felhantering med
  statistik samt diagnostik för identifierade ofullständiga set.
- **REPAIR-PORTAL-FORM-ORIGIN:** säker referrer-policy för webbportalens
  formulär, bibehållen CSRF/originkontroll och begripligt fel vid avvisning.
- **CHANGE-COVERAGE-GAP-FOCUS:** gemensamma preliminära stödgrupper,
  andelar för bitar och grupperade deltyper, prioriterade bristkategorier
  och exakta delnummer. Förvald bristlista, filter, lokal bild på begäran
  och MCP summary/gaps; behåll råstatusar och full rapport.
- **CHANGE-COVERAGE-EXPECTED-FAMILIES:** källgrundade generella
  förväntningar på kopplingsfamiljer för bättre identifiering av delvis
  stöd utan individuella specialregler eller sänkta verifieringskrav.
  Automatisk primitiv- och namnbaserad evidens med separata manuella
  tillägg; verifiera mot 60312, 60383 och 31088 innan bred baseline.
- **CHANGE-COVERAGE-GEOMETRY-IDENTITY:** härled mekaniska referenser
  för setanalys från källgrundade tryckrelationer, identiska nummer med
  namnevidens och rena LDraw-färgreferenser. Bevara källidentitet och
  tvetydiga gjutformer. Verifiera med 60383, 60312 och 31088.
- **CHANGE-COVERAGE-INVERTED-SLOPES:** undersök försänkta undersidesfästen
  med inre stoppringar och validera generella geometriregler, inklusive 3665a/b.
  Kontrollera djupa bottenkaviteter på flera höjder och befintlig
  kollisionsvalidering, utan att välja en tvetydig gjutform.
- **CHANGE-COVERAGE-MINIFIG-HEAD:** verifiera generell huvud- och
  huvudbonadsfamilj med standardstuds och källgrundade nedsänkta
  hattfästen. Små accessoarhål markeras som separat brist; halsens
  överkroppssida verifieras i kroppssteget.
- **CHANGE-COVERAGE-ASSEMBLIES:** källgrundade stela sammansättningar
  med externa kopplingar utan att exponera interna fästen.
- **CHANGE-COVERAGE-MINIFIG-BODY:** höfter, överkropp, fötter, händer
  och tillbehör; verifiera mekaniska familjer före aktivering.
- **CHANGE-COVERAGE-VARIANT-IDENTITY:** källbelagd gemensam studprofil för
  samtliga explicita gjutformsalternativ och neutral mekanisk färgvariant
  för standardben, utan att välja exakt identitet. Verifiera förlängda studs.
- **CHANGE-COVERAGE-RIGID-CATEGORIES:** aktivera Cone, Dish, Fence, Plane,
  Rock och Tail med befintliga kontakter och kollisionskontroll. Underlag
  från 41741 och 60320; inga nya kopplingsregler.
- **CHANGE-COVERAGE-NAMED-IDENTITY:** utöka källbelagd samma-nummer-
  evidens för paneler, ramar, behållare och standardhuvuden med direkt
  tryckparent; bevara exakt identitet och alla konflikter.
- **CHANGE-COVERAGE-WHEEL-IDENTITY:** undersök hjulvarianter och
  hjulfästen från 60320/41741, återanvänd verifierad mekanik där möjligt.
  Belägg offsetfälgens däckprofil från officiella stela sammansättningar
  och geometri; identifiera endast källbelagd skårad variant i Coverage.
  Förstärkta gjutformer utan LDraw-geometri förblir olösta.
- **CHANGE-COVERAGE-MOLD-REFERENCE:** direkt Rebrickable M-relation som
  approximativ geometrireferens när exakt LDraw-geometri saknas.
  Separat stödstatus och proveniens i webb, MCP och exporter.
- **CHANGE-MOLD-BUILD-INVENTORY:** valbart approximativt modellinventarium
  med originalets fysiska ID, separat geometrireferens, kvantiteter och
  exportproveniens; återanvänd ordinarie placerings- och kollisionskontroll.
  Opt-in via resolve_inventory/create_model, fryst modellbunden referens
  och validering genom befintliga familjer. Automatisk färgöversättning
  från komplett Rebrickable-set hanteras inte i detta steg.
- **CHANGE-SUBMODEL-ATTACHMENT:** separata byggutkast med kvarvarande
  lager, rigid sökning och atomär montering med revisioner, mekanisk
  validering, gruppmetadata, undo och hierarkisk MPD-export.
- **CHANGE-SUBMODEL-EDIT:** flytta/rotera och lossa en monterad grupp
  som enhet med validering av efterföljande delar och lager. Exakt
  rigid korrigering, valbar pivot, dry-run, bildförhandsvisning och
  atomär återställning; ingen automatisk snap eller kedjedemontering.
- **CHANGE-SUBMODEL-NESTING:** nästlade grupper, oberoende kopior,
  mekanisk validering i varje byggkontext, rekursiv MPD-export och
  automatiserad verifiering av byggsekvens i LEGO Renderer. Praktisk
  acceptans av renderad instruktions-PDF görs separat efter deploy.
- **CHANGE-COVERAGE-HEADWEAR-PIN:** små accessoarpinnar och tillhörande
  hål, separat från 3.2 mm bar och Technic-pin.
- **DEV-067 – Bred täckningsbaseline:** 31088, 60383, 41013, 41098, 60320,
  41318, 60283, 43208, 60453, 60369, 41712, 31173 samt LDraw-katalogen;
  jämför och prioritera generella mekaniska familjer. Kör full kataloganalys
  på begäran snarare än i varje CI-körning.

DEV-063 är oberoende av pågående praktisk modellbyggnadsacceptans.


## Teknisk refaktorering (IMPROVE)

Efter delmodellshierarki prioriteras beteendebevarande refaktorering,
för att möjliggöra säkra funktionella utökningar. Ingen ändring av
MCP-kontrakt, mekaniska toleranser eller databasformat i denna serie.
Varje steg verifieras separat med den befintliga CI-kedjan.

- **REF-001 – Självständiga MCP-integrationstester:** dela upp
  `test_wall.py` i namngivna testfall efter ansvar, med gemensamt
  teststöd och isolerad server/modell per scenario. Bevara samtliga
  tidigare anrop, assertions och MPD-utdata.
- **REF-002 – Gemensam placeringsfiltrering och diagnostik:** extrahera
  överlappande filter- och placeringskontroller till
  `placement_validation.py` utan att ändra kandidater, sortering,
  budget eller diagnostiska svar. Förbered ankar- och modellrelativa
  krav en gång per anrop; sökning stoppar vid första filteravslag,
  exakt diagnostik redovisar samtliga filteravslag och lyckad metadata.
  Gemensam klassificering bevarar skillnaden mellan grova sökräknare
  och detaljerad diagnostik, inklusive konservativ kollisionsfallback.
  Engine behåller modellåtkomst, lager, rangordning, kandidatskapande,
  budget och svar. Mekanisk geometrivalidering ändras inte.
- **REF-003 – Dela Engine-ansvar:** separera modellstate, lager och
  byggoperationer inkrementellt, med oförändrad fasad och revisioner.
  `model_state.py` äger dataklasser, modellcache, gemensamt lås,
  ägar- och revisionskontroll, snapshots, återläsning, ändringscommit
  och modell-/delmodellutkastens livscykel. `model_inventory.py`
  äger lagerförberedelse, färg- och delregler, gjutreferenser,
  tillgänglighet, BOM och katalogfiltrering utan att skriva modellstate.
  Engine delegerar till båda och behåller den atomära orkestreringen
  av placering, transformation, undo, inspektion och MPD-export.
  Inga ändringar av lagringsformat, MCP-verktyg, kandidat-ID:n,
  mekaniska algoritmer eller sökbudgetar.
- **REF-004 – Mekanisk validering:** separera identifiering av
  kopplingar, kollisionskontroll och kontaktsäkring, behåll samma
  gemensamma slutposevalidator och verifieringskrav.
  `connector_profiles.py` äger källbelagd komplettering av
  kopplingsprofiler, familjepredikat och kapacitetsklassificering;
  `mechanical_collision.py` äger solidkontroll, det gemensamma
  solidlåset och befintliga kavitetsförfiningar;
  `mechanical_contacts.py` äger exakt säteskontroll, blockerare
  och verifiering av stödda kontakter/ankarkrav.
  Mechanics behåller katalog, cache, förslag och en enda
  slutposevalidator som initierar evidens, kontrollerar kollision först
  och endast därefter verifierar kontakter. Ingen ändring av toleranser,
  källkrav, ordning, konservativ fallback, evidensgräns eller MCP-kontrakt.
- **REF-005 – MCP-verktygsregistrering:** fördela verktygen per
  funktionsområde med identiskt publikt verktygskontrakt.
- **REF-006 – Delidentitet och täckning:** frikoppla gemensamma
  bedömningar från rapport- och webbformulärslogik.
- **REF-007 – Webbansvar:** separera presentation, transport och
  verksamhetslogik där nyttan är tydlig.

- **REF-008 – Gemensamma geometriprover för studfästen:** flytta
  geometriska observationer till `stud_geometry.py`: nominella mått,
  provpunkter, öppning, instick, takdjup, lager-/anliggningsytor, radiella
  kontakter samt omslutande och motstående grepp. Brick, curved, headwear
  och stud_cavities väljer fortsatt sina egna kandidater, djup, provpunkter
  och policyer. Stud_clearance importerar det gemensamma radievärdet;
  voxel- och facetterad meshvalidering förblir separata. Inga ändrade
  toleranser, profiler, passivklassificeringar, sökregler eller MCP-kontrakt.
  Verifiera exakt före/efter för profiler, ordnade förslag, och slutposeevidens
  samt geometriska gränsvärden och familjernas skilda greppkrav.
- **REF-009 – Typade placeringsförslag och rangordningspolicy:** bär
  monteringsförslagets genereringsväg med posen (`PlacementProposal`),
  även för omvänd montering, och samla befintliga rangordningsnycklar
  före respektive efter mekanisk kontroll i `placement_ranking.py`.
  Den första genereringsvägen vinner vid deduplicering; övriga anrop
  (symmetri, delmodeller och transformationer) behåller pose-fasaden.
  Behåll deduplicering, förslagsordning, budget, filter, kandidat-ID:n,
  diagnos och MCP-kontrakt. Verifiera identiska ordnade förslag, kompletta
  söksvar och rangordningsprioritet i båda faserna.
- **REF-010 – Återstående placeringssökningsansvar:** utvärderas efter
  REF-009; genomförs endast vid kvarstående tydlig underhållsnytta.

REF-001–004 prioriterades före nästa större funktionella utökning. Efter godkänd REF-004 prioriteras DEV-059A–D före REF-005–007 enligt beslut 2026-12-20.
Praktisk acceptans av delmodellsinstruktioner är fortfarande separat.

## MCP: kopplingsstyrd byggavsikt (beslut 2026-12-22)

Målet är att minska felmonteringar och felsökningsanrop utan att överlåta
tolkningen av bygginstruktionen till motorn. Varje steg är en separat
verifierbar leverans/PR; praktiska referensfall testas mellan etapperna.
Kopplingskrav ska aldrig kringgå den gemensamma mekaniska validatorn.

1. **MCP-01A – Gemensamma kopplingsidentiteter:** källgrundade versionsbundna
   adresser i del- och modellpreview samt valbar avgränsad inspektion;
   observerad mating, okänd status och numrerade markörer. Verifiera stabil
   identitet över vyer och revisioner, studs/pinnar/axlar/clips, oförändrad
   modell och äldre anrop. Ingen ändring av sökning eller commit.
2. **MCP-01B – Kopplingsstyrd enskild placering:** efter REF-009, krav på
   uttryckliga mål-/källkopplingar med verifiering av samtliga begärda
   kontakter genom sökning, diagnostik och commit, inklusive negativa testfall.
3. **MCP-03 – Förklarande sökdiagnostik:** budgeterad fördjupning av
   filteravslag, blockerare och förslag utan att ändra normala sökresultat.
4. **MCP-02 – Visuell feldiagnostik:** återanvänd strukturerad evidens för
   att visa avvisad pose och blockerare utan mutation. Verifiera faktisk PNG.
5. **MCP-04 – Modellram:** enhetliga koordinatkonverteringar, units för studs
   och plates och semantiska rotationer; testa likvärdighet med råa poser.
6. **MCP-01C – Delmodeller/flerdelssökning:** samma hårda kopplingskrav i
   delmodell- och byggstegsflöden, igen verifierade vid atomär commit.
7. **MCP-06A – Visuell orientering:** förbättra relevanta vyer, axlar och
   rotationsjämförelser; återanvänd befintligt preview-kontrakt.
8. **MCP-05 – Framförhållning:** begränsad framtida kontroll på privat
   sökgren, utan att förbruka framtida delars lager i den sparade modellen.
9. **MCP-08 – Byggstegsspårbarhet:** valbar extern referens, bevarad genom
   snapshot, mutation och export.
10. **MCP-07A – Konsekvensanalys:** identifiera berörda instanser och
    kontaktvägar utan automatisk demontering.
11. **MCP-07B – Kombinerad korrigering:** endast om befintliga atomära
    verktyg inte räcker; explicit urval och rollback vid fel.
12. **MCP-06B – Formanalys:** avgränsad experimentell utvärdering; inför
    endast generella, verifierbara egenskaper med tydligt evidensstöd.

Modellbyggarens avsiktsstyrning och visuella jämförelser uppdateras
successivt i dess eget repository när nya motorfunktioner blir tillgängliga.

## Webbportalen: manuell byggning (beslut 2026-12-23)

Ändrat avsett beteende: portalen får, utöver visning, låta ägaren bygga
vidare på sin modell när människan redan vet var nästa del ska sitta.
Motorn äger fortfarande all mekanisk validering; webben får inte placera
något som MCP inte kan placera, och ingen egen valideringslogik införs.

**WEB-01 – Manuell byggning, första version.** Omfattning: välj del och
färg, klicka i 3D-vyn för en spökdel på närmaste verifierade placering,
byt orientering, stega mellan giltiga positioner (vänster, höger, bort,
närmare, upp, ner), montera, ångra senaste och montera första delen i en
tom modell. Geometri hämtas per del och färg, inte hela modellen om.

Acceptans: endast motorns kandidat-ID kan monteras; ägarisolering,
revisionskontroll och CSRF gäller alla anrop; befintlig visning,
MCP-kontrakt och sökresultat är oförändrade; flödet är kontrollerat i en
riktig webbläsare.

Ingår inte: dra-och-släpp, fri placering utan verifierad kontakt, flytt
eller borttagning av godtycklig monterad del, delmodellmontering.

**WEB-02 – Enklare delval.** Miniatyrbilder i dellistan och en pipett som
väljer del och färg från en monterad del. Endast webbläsaren; inga nya
serveranrop utöver befintlig geometri.
