# LEGO Construction Engine

En lokal MCP-server för att sätta ihop verkliga LDraw-delar via placeringsförslag från FormBlocks. En klient kan välja tillåtna delar, skapa modellen, placera delarna, ångra och exportera MPD med byggsteg och dellista. Modeller kan sparas i en extern PostgreSQL-databas eller ligga i processminnet vid lokal testning.

Katalogen använder LDraws metadata och identifierade kopplingsgränssnitt från FormBlocks. Upprätta studs stöds för `Baseplate`, `Brick`, `Plate`, `Slope`, `Tile` och fordonsdelar i `Car`, `Panel`, `Wedge` och `Windscreen` när FormBlocks hittar gränssnitten. Ett chassi kan vara ankare via toppstuds. Delar i kategorin `Vehicle` tas in i katalogen när motorn hittar en hjulpinne eller ett studgränssnitt som den känner igen. Det omfattar även främre hjulhus, karossdelar och fordonsbaser utan hjulpinne. MCP-provet monterar bland annat 98835 (från 60283), 93587, 93597, 80567 och 93591 samt kontrollerar att ett möjligt monteringsläge för 98835 avvisas när däcket tar plats. Fordonsbasen 510 kan vara ankare via toppstuds. Identifiering av studfästen innebär inte stöd för en eventuell separat hjulupphängning eller rörlig mekanik. Provet monterar två fälgar och däck på `24055`. För en del som ska monteras ovanpå chassit behöver motorn hitta ett underfäste. Kategorierna `Technic` och `Wheel` omfattar även raka axlar och kompatibla hål. Det gäller till exempel hjul med kryssaxelhål, även kompletta hjul med däck som är definierade som en del i LDraw. Technic-kategorin omfattar också släta pinnar och friktionspinnar med geometri för runda pinnhål. Kategorierna `Bar` och `Antenna` samt delar med clips eller handtag i de andra stödda kategorierna kan monteras via clips och stänger.

Kategorierna `Door` och `Window` använder samma identifierade kopplingsgränssnitt som övriga katalogen. Det omfattar bland annat vänster- och högerbildörrar (3821/3822, 92262/92263) samt fönster- och dörramar i flera storlekar. Placeringarna är styva: dörrarnas rörelse och infästning av öppningsbara fönsterglas som 86210 är ännu inte verifierade.

Kategorin `Bracket` omfattar vinklade och förskjutna fästplattor med identifierade kopplingar. För nedåtriktade flänsar kan fästets undersida ligga högre än delens nedersta punkt. Motorn hittar då monteringsplanet från LDraws öppna kaviteter och kontrollerar åtkomsten i hela meshgeometrin. Eventuell felaktig voxelfyllnad i den verifierat öppna kaviteten tas bort vid kollisionskontrollen; flänsen får fortfarande inte tränga in i andra delar. MCP-provet monterar bland annat `73562`, `5712`, `36840`, `73825`, `99207`, `99781`, `44728` och `2436a` och fäster vanliga plattor eller tiles på dem. Även om delens nedre fästen redan är identifierade kan motorn återvinna saknade fästen under ett upphöjt plattplan. En faktisk uppåtriktad stud ger en kandidat en platthöjd (8 LDU) nedanför sitt plan; hela den utplattade LDraw-meshen måste visa verklig anläggningsyta, fritt inträde, tak och omslutande grepp. Inga delnummerprofiler krävs. I den låsta LDraw-versionen tillför detta 33 fästen på tio konsoltyper, bland annat `73562`, `18671`, `5712`, `11215` och `4732`. Befintliga fästen bevaras och vanlig placerings-, kollisions- och kontaktvalidering gäller fortsatt.

Kategorierna `Wing` och `Arch` använder samma studmekanik. Kilplattor med en explicit öppen monteringskavitet kan kompletteras med studpositioner som FormBlocks undersidesprov bekräftar, även om den redan hittat ett centrumfäste. MCP-provet monterar `51739` på en 2 x 2-platta, samt vänster- och högervarianterna `41769` och `41770` (även deras aktuella LDraw-ID:n `41769a` och `41770a`) via identifierade ändfästen. Bågarna `3659`, `92950` och `3307` monteras över två separata pelare och binder ihop dem; ett hinder i bågens öppning avvisas vid kollision. Alla möjliga monteringslägen och fästen hos varje delvariant är inte verifierade.

Kategorierna `Container`, `Tap` och `Minifig Accessory` använder befintliga stud- och clip/bar-kopplingar när FormBlocks känner igen dem. MCP-provet monterar låda 30150, kran 4599b och surfbräda 90397 med studs, samt 64644, 92585, 76700 och 4349 i en clip. Accessoarer vars LDraw-beskrivning anger exempelvis snöre, rep, nät, flexibel piska eller hel kedja undantas; motorn simulerar inte flexibla delar eller rörlighet. Delar utan igenkänd koppling stöds inte enbart genom sin kategori.

För `Tile` och `Slope` utan igenkänt underfäste finns ett kompletterande geometriprov på studrutnätet. För slopes med redan identifierade underfästen kompletteras även geometriskt verifierade försänkta monteringsplan. Rundade tiles kan ha avbrutna väggar runt fästet och slopes kan ha ett försänkt monteringsplan. Provet kräver fri åtkomst för studen, tak, anliggningsyta och omslutande närliggande väggkontakter från LDraws fullständiga mesh. Det gäller även mönstrade och spegelvända referenser. MCP-provet monterar bland annat kvartscirkeln `25269`, dess mönstrade variant `25269p01`, halvrunda `1748` samt `29119` och `29120` på studfästen. Regressionstestet för `11477` och `15068` verifierar kopplingar på två höjdnivåer och placeringar där bara ett underfäste används. Ett stud under en geometriskt verifierad försänkning kan undantas från den rektangulära footprint-blockeringen endast när den exakta placeringens solidkollisionskontroll redan godkänts. Överhäng som kolliderar med en stödplatta avvisas av den oförändrade kollisionskontrollen. När avsmalnande undersideskonturer inte ger ett giltigt rutnät används delens identifierade toppstuds som kandidatpositioner för underfästen. Samma geometriska prov krävs för varje kandidat; toppstuds i sig är inte belägg för ett underfäste. Regressionen verifierar fyra underfästen i mittsektionen av `52501` (lokal Y=24 LDU) och fyra underfästen på `5119`, samt avvisar falska lägen och verkliga kollisioner. Fysisk passform och alla tänkbara monteringslägen är inte verifierade.

Delvis identifierade rundade plattor och tiles kan också sakna underfästen även när FormBlocks redan hittat centrum- eller tubfästen. För `Plate` provas saknade säten en standardplatthöjd under verkliga toppstuds vid lägsta monteringsplanet. För runda, rundade eller kurvade `Tile` provas saknade standardrutnätspositioner även med befintliga fästen. Samma krav på fri insticksvolym, tak, anläggningsyta och omslutande grepp gäller; native-fästen och kollisionskontrollen bevaras. Bland annat kan tre `18980` staplas med tio studkontakter per skarv; kompletterade säten provas även på `30357`, `30565`, `6003`, `22888`, `5520`, `67095` och `7212`. Tiles utan toppstuds får inga påhittade toppfästen.

För `Brick` vid standardhöjd (24 LDU) kan samma toppstudsrutnät belägga saknade fästen i djupare kaviteter. Fritt instick, tak, anläggningsyta och omslutande grepp på tre höjder krävs; små avrundningsfel i befintliga grid-fästen korrigeras enbart mot identifierade toppstuds. Motorn skiljer på grepp och passiv tangentkontakt i de diagonala mellanrummen hos rundade klossar. En sådan passiv position kan endast frigöra ett annars felaktigt footprint-avslag efter godkänd solidkontroll, utan att räknas som kontakt eller frikoppla en upptagen socket. Stapling i båda byggordningarna provas på tio klosstyper, bland annat `3063b`, `2577`, `5152`, `47974`, `3941`, `6143`, `6222` och `18897`.

Upprätta studkopplingar kan verifieras och sökas oavsett byggordning: en ny del kan monteras ovanpå eller under en befintlig del. Vanliga placeringsförslag prioriteras före rena undersidesinsättningar om inget mer specifikt läge efterfrågas. `anchor_top_region` kräver fortfarande en kontakt på ankarets toppstuds, och `side_studs_only` kräver sidokontakt. Alla 15 underfästen på `18980` (tio ordinarie och fem offset-rörfästen) bevaras; regressionen monterar 1×3, 1×4 och 1×5-plattor på centrumraden i båda ordningarna, inklusive halvstudsförskjutning. Faktisk monteringsväg och fysisk passform är inte verifierade.

En rektangulär footprint från FormBlocks kan också blockera en fri stud vid en oregelbunden del, trots att den verkliga geometrin lämnar plats. Motorn förfinar då enbart studblockeringen vid den exakta, redan kollisionskontrollerade slutposen: studens cylindriska infästningsvolym måste vara fri från inträngande voxlar i den andra delens kända solidgeometri. Tangentiell kontakt med en vägg eller anliggningsyta är tillåten; kontrollen använder hela voxelcellen, inte dess samplingspunkt, och behåller den ordinarie kollisionskontrollen. En omatchad kompatibel socket, okänd eller för grov solidgeometri och övriga blockerade kopplingar släpps inte igenom. Regeln gäller oavsett delkategori och byggordning; minst en verklig ledig koppling krävs fortfarande. Regressionstestet för steg 12 i 60312 placerar `3710` med två av fyra underfästen på `3020` mellan två hjulhus `98282` och provar även omvänd monteringsordning, kollision och upptagna kopplingar. För steg 35 provas motsvarande vindruta `57783` på två separata sidoplattor, med två oanvända underfästen och studs som ligger tangentiellt mot innerväggen. Båda byggordningarna samt intrång och tangentkontakt på voxelcellnivå verifieras.

Om cylinderprovet avvisar en stud vid en facetterad innervägg kan motorn dessutom prova den verkliga LDraw-primitiven `stud.dat` eller `stud2.dat` i dess ursprungliga orientering. Den kräver fullständig mesh, ett normalt undersidesplan och fri åtkomst från undersidan, och testar varje närliggande triangel mot studens öppna 16-sidiga volym. Endast 0,002 LDU källavrundning tillåts. Detta löser bland annat `18973` (även `18973p01`), `18972`, `65632`, `65633`, `76796` och `41883` utan delnummerundantag. De sex första provas i båda byggordningarna; `41883` har en separat begränsning i omvänd snappning. Ingen ny socket skapas och den befintliga solidvalideringen, upptagna fästen och krav på verkliga kontakter gäller fortfarande. Fysisk passform och monteringsväg är inte verifierade.

De samplade geometriproverna för studfästen finns gemensamt i `lego_engine/stud_geometry.py`: fri insticksväg, öppet monteringsplan, takdjup, anliggningsytor och radiella kontakter. Plates/tiles/slopes, bricks, huvudbonader och konsoler väljer fortfarande sina egna provpunkter och greppkrav. Passiv tangentkontakt räknas inte som ett fäste. Voxel- och exakt facetterad meshfrigång förblir separata valideringar; ingen förändring av toleranser eller MCP-kontraktet.

För `Bar`-delar med clips där FormBlocks saknar en koppling kompletteras den från meshgeometrin. Inlinade gripklor identifieras genom en 8 LDU bred öppen cylindrisk gripyta med omslutande kontakter vid flera tvärsnitt. Genombrutna skaft med en partiell cylinderprototyp accepteras bara på sammanhängande avsnitt med intakt omkrets och fri bar-yta enligt FormBlocks. MCP-provet monterar `48729a`, `48729b`, `3484` och det flyttade ID:t `48729` i vanliga clips och sätter en bar i respektive gripklo. Samma identifiering hittar clips i `30095` och `6020`. Fel axeltyp och upptagna gripytor avvisas. Fysisk snäppning och rörelsebanor testas inte.

Hjul med den gemensamma LDraw-fälgkroppen `s/93593s01.dat` (6.4 × 11) använder befintlig `wheel_pin_bore`: även 93593, 93594, 93595, mönstrade varianter och 30838 kan monteras utan del-ID-undantag. 21445 (1×2 plate med hjulpinne), 4600, 4488, 24055 och 39767 har redan verifierade hjulpinnar. Den exakta förstärkta varianten 66897 saknas i det pinnade LDraw-biblioteket. 21445 är ett närbesläktat alternativ, inte en automatisk alias eller exakt ersättning. Den nya fälgprofilen verifierar hjulmontering, inte däckpassning för denna fälgfamilj.

För offsetfälgar kan tvådelade officiella LDraw-hjul/däck-shortcuts och
matchande cylindriska band belägga däckets monteringsplan utanför fälgens origo.
Befintlig däckprofil och kollisionskontroll används. 6014b med 87697 eller
6015 och äldre kompatibla hjulhållare är verifierade; 6014a har samma däckprofil
men inget verifierat hjulpinnshål. Vid setanalys kan den direkt namngivna
skårade fälgvarianten korrigera ett äldre flyttat design-ID som mekanisk
referens, inte som exakt inventarie-ID. Se [hjulvarianter](docs/coverage-wheel-identity.md).

`bar_socket` kompletterar FormBlocks för `Bar`, `Minifig Accessory` och `Antenna`: inverterade slutna cylinderreferenser måste ha 3.2 mm diameter, fri öppning, cylindrisk insida i flera tvärsnitt och en verifierad botten. En stång måste sitta helt i hylsan vid sitt ena ändläge; upptagna lägen och kollisioner avvisas via samma slutposekontroll. Paddelhuvud 31990, stånghylsor 11090, 23443 och 84868 omfattas av samma geometriregel. Det är inte en generell regel för alla hål och genomgående hål omfattas inte av den. Fysisk passform är oprövad.


FormBlocks identifierade sidostuds kan ta emot kompatibla studfästen längs modellens X- och Z-axlar. `list_parts` visar `side_stud` för delar med sidostuds i sin LDraw-orientering, till exempel `30414` och `87609`. Ange `side_studs_only: true` i `find_placements` för att söka enbart sidoplaceringar. Med `anchor_id` måste sidokontakten sitta på just den angivna delen. En sådan placering redovisas med både `stud_contact` och `side_stud_contact`. FormBlocks kontrollerar kollision och om fästet är ledigt även när en vanlig kloss eller platta har vridits på sidan.

City-fälgar med identifierad hjulpinnsborrning kan monteras på hjulpinnar som LDraw beskriver med `wpin`-primitiver. Däck med identifierad centrumkanal listas under `Tyre` och monteras på fälgar med matchande bredd och anliggningsyta. Det är verifierat för fälg `11208` och däck `11209` på chassi `65202` från 60312, samt fälgen på hjulplatta `4600`. Varje fälg och däck läggs till som en egen del. Hjulpinnarnas fälgstöd omfattar även `4624` och fälgar med LDraw-primitiven `wpinhol2.dat`, inklusive `30027b`–`30027d` och `6014b`. MCP-provet kontrollerar att alla fem kan monteras på hjulplatta `4600`. Motorn kan läsa däckprofiler med koniska övergångar och fälgar byggda av cirkelsektorer. MCP-provet verifierar däck `3641` och `4084` på fälg `4624` samt `30028b` på `30027b`. Det avvisar däck med fel diameter eller bredd. Ihåliga hjulpinnar med LDraw-primitiven `wpin5a.dat` kan kombineras med en anslutande `wpin5e.dat` för att få fästets fulla längd. MCP-provet hittar monteringslägen för `4624`, `30027b` och `11208` på hjulhållarna `39767` och `7222`. Hjulhus med en uttryckligt modellerad, öppen fästkavitet i LDraw kan monteras på studs vid kavitetens höjd. Provet för 60312 monterar fyra hjulhus `50745` över hjulen på chassi `65202` och kontrollerar att ett förskjutet hjulhus avvisas vid kollision med däcket. Det lägre hjulhuset `28326` använder samma geometritolkning.

Motorn skiljer även förstärkta, breda hjulpinnar (LDraw-subdelen `40687s02.dat`) från de mindre City-pinnarna. Ett nav med motsvarande försänkta borrning identifieras från cylinderytorna. Fälgens däckanliggning kan vara uppdelad av en öppen försänkning. MCP-provet monterar två fälgar `55981` och däck `58090` på hjulhållaren `40687` (hjulkedjan i 60453). Samma däckprofil finns i `30391`, `30648`, `35578`, `56891`, `89201` och `92402`, som också provas i placeringssökningen. Fel pinnfamilj och fel däckprofil avvisas. Den breda hjulpinnen härleds endast när den igenkända subdelen används; andra förstärkta pinnar behöver fortfarande belagda gränssnitt.

`list_parts` filtrerar på LDraw-kategori (`category`), del-ID eller beskrivning (`query`). Svaren visar delens kategori och möjliga kopplingsgränssnitt. Använd `limit` och `offset` för fler träffar. Ett utelämnat delurval betyder alla stödda delar. En angiven lista med del-ID:n begränsar sökning och placering, även när listan är tom. Kända flyttade LDraw-ID:n som `3023` fungerar fortfarande när de anges uttryckligen. LDraw-alias som `99563` tolkas genom sin källreferens. Om ett vanligt ID inte finns i LDraw söker motorn en entydig, exakt `BrickLink`-nyckel i LDraws metadata. Ange `bricklink:ID` eller `rebrickable:ID` för att uttryckligen välja källa, exempelvis `bricklink:3660`. Om flera källposter använder samma ID avvisas det i stället för att gissa variant. Befintliga LDraw-ID:n har företräde vid okvalificerad sökning, även när de inte stöds. `list_parts` och `inspect_model` visar både begärt `part_id` och `ldraw_id`; MPD och dellista använder LDraw-ID:t. En tillåtelselista gäller exakt de begärda ID:n (den öppnar inte automatiskt andra alias till samma del). Kopplingsgränssnitt och kollisionskontroll krävs fortfarande. Dekorerade bitar ersätts inte automatiskt med odekorerade.

**Geometrisk katalogsökning:** Kombinera `category`, `query`, `required_connections` (alla angivna kopplingsgränssnitt måste finnas), `min_size_ldu`, `max_size_ldu` och `minimum_quantity`. Gränserna gäller hela delens XYZ-dimensioner i LDU inklusive utskjutande studs; en studbredd är 20 LDU. X och Z får byta plats som vid ett kvarts varvs rotation kring Y (avaktivera med `allow_horizontal_rotation: false`). `size_ldu` visar alltid dimensionerna i delens lokala LDraw-orientering. Till exempel hittar `{"category":"Plate","max_size_ldu":[40,12,20],"required_connections":["top_stud","underside_stud_socket"],"minimum_quantity":2}` plattor som ryms inom 2 x 1 studs och finns i minst två exemplar. Utan `minimum_quantity` visas även slutsålda delar; obegränsat inventory uppfyller alla antalskrav. Filter kombineras före paginering. Begränsa gärna breda sökningar med kategori eller text först, eftersom geometrin måste analyseras för kandidater. En katalogträff är inte en verifierad placering; använd `find_placements` för det.

Större däck kan ha separata anliggningsytor och en bredare hålighet i mitten. Motorn läser kompletta inåtvända LDraw-ringar och koniska övergångar, samt uttryckliga polygonringar med matchande skuldror för fälgar utan motsvarande primitiver. MCP-provet monterar 56898 på 56904 och 70695 på 56145 respektive 54087, med fälgen monterad på kryssaxel. Fel bredd, diameter och dubbla däck avvisas. Stödet omfattar källbelagda ringprofiler, inte godtyckliga däckformer.

LDraw-kategorierna `Support`, `Cylinder`, `Exhaust`, `Plant`, `Cone`, `Dish`, `Fence`, `Plane`, `Rock` och `Tail` använder samma identifierade kopplingsgränssnitt som resten av katalogen. Delarna måste ha minst en igenkänd koppling. Beskrivningar som uttryckligen anger Duplo, Quatro, Primo eller flexibla delar undantas i dessa kategorier. MCP-provet monterar bland annat stöd `3940b`, cylinder `58176`, avgasrör `65571`, samt växtdelarna `2435`, `32607` och `51270`. Cylindern kan monteras i clip `4085d`, medan `15712` avvisas vid kollision. De sex nya kategorierna verifieras med två monteringar vardera i [kategoriprovet](tests/test_catalog_categories.py). En kategoriaktivering är inte ett löfte om alla kopplingar; delar utan identifierade kopplingar avvisas fortfarande. Se [kategoritäckning](docs/coverage-rigid-categories.md).

En frivillig inventeringskontroll för sex referensset (60312, 60383, 60453, 60283, 60287 och 60369) finns i `tests/fixtures/reference-inventories.json`, med källor och avgränsning. Kör från projektroten med samma PYTHONPATH som testsviten: `python scripts/audit-reference-inventories.py --ldraw /path/to/ldraw`. Den rapporterar källtrogna del-ID:n, identifierade kopplingsgränssnitt och kvarstående poster; det är inte en provbyggnad av seten, och klistermärkesposter ingår där de finns i inventeringsunderlaget.

Standardminifigurer kan byggas av en stel överkropp, höft/ben-sammansättning, huvud, huvudbonad och tillbehör. Motorn skiljer på halsens djupa tapp, det nycklade dubbla höftfästet, studfästen under fötterna och på benens baksida samt handens vinklade clip/bar-grepp. Sammansatta delar behåller sina interna LDraw-transformer; upptagna interna kopplingar exponeras inte. Placeringssvaren visar `minifig_neck_contact` och `minifig_hip_contact`. En komplett upprätt figur och greppade bartillbehör är digitalt verifierade, men individuella axel-, handleds- och benleder samt rörliga figurer stöds inte generellt. Se [minifigurernas mekanik](docs/minifig-body.md).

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
`allow_mold_references`. Se [gjutformsreferenser](docs/coverage-mold-reference.md).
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
[variantidentifiering](docs/coverage-variant-identity.md) och
[utökad namnidentifiering](docs/coverage-named-identity.md).
Webb, MCP och exporter visar evidensen;
summeringen anger antal bitar bedömda via mekaniska referenser.
Rebrickable-kategorier redovisas separat (även vid okänd LDraw-identitet).
Detekterade kopplingar är inte bevis för full fysisk passning.

Data och databas distribueras inte i Git eller containerimage. Privat
installation ansvarar för att aktuell användning följer Rebrickables
villkor; rätt till vidarepublicering har inte fastställts. Övrig Coverage,
`--inventory`, modellbyggande och serverstart fungerar utan katalog.
Setanalys via webbportal och MCP kräver en tillgänglig snapshot.


Med `find_placements` anger `anchor_id` vilken befintlig del den nya delen ska ha kontakt med. Ange `position_ldu` för önskat delorigo med `position_tolerance_ldu` per axel (standard 0,001 LDU), eller `bounds_ldu: [[xmin, ymin, zmin], [xmax, ymax, zmax]]` för ett inklusivt område i modellkoordinater. Använd `quarter_turns` (0–3 runt modellens Y-axel) eller en niovärdig `rotation_ldraw` från en tidigare kandidat. Filtren kan kombineras och tillämpas före budgeten för kollisionskontroll och resultatgränsen. `filtered_out` räknar förslag som filtrerades bort under sökningen. `rejected` beskriver kontrollerade placeringar som avvisades. Övriga delar i modellen ingår fortfarande i kollisionskontrollen.

### Begränsa antal delar

`create_model(inventory={"3020": 1, "3004": 2})` anger ett ändligt inventory med antal per exakt, stött del-ID. Antalen är icke-negativa heltal och delas mellan alla färger för samma ID. Del-ID:n som saknas har noll i lagret. En samtidig `allowed_parts` begränsar ytterligare vilka lagerförda delar som får användas. Om `inventory` utelämnas gäller tidigare beteende med obegränsat antal inom delurvalet.

`list_parts` visar `quantity_remaining` för varje lagerfört del-ID inom urvalet. `inspect_model` visar totalt, monterat och återstående antal per lagerpost. Sökning förbrukar inget. Enskild montering kräver ett exemplar och symmetrisk parmontering kräver två. Om antalet inte räcker returnerar sökningen `diagnostic: "insufficient_inventory"` med efterfrågat och återstående antal före geometrisk sökning. Monteringen kontrollerar lagret vid aktuell modellrevision. `undo` frigör den del som tas bort.

#### Inventarium med färger

Om de fysiska bitarnas färger är kända, använd i stället `color_inventory`.
Ange LDraw-färgkod och antal per kombination, exempelvis:

```json
{"color_inventory":[
  {"part_id":"3020","color":7,"quantity":1},
  {"part_id":"3023","color":4,"quantity":2},
  {"part_id":"3023","color":1,"quantity":1}
]}
```

Här finns två röda och en blå 1×2-plate, inte tre valfria färger. Färgkoder
måste vara kända LDraw-koder; 16 (ärvd huvudfärg) och 24 (kantfärg) är inte
fysiska lagerfärger. Antalen är icke-negativa heltal. Saknade kombinationer
har noll saldo. Anropet får inte kombinera `inventory` och `color_inventory`;
uteblivna båda innebär obegränsat lager. En tom lista innebär noll lager.
Motorn validerar delens katalogstöd och färgkoden, men intygar inte vilka
färgvarianter som faktiskt tillverkats; lagret är användarens deklaration.

Verifierade katalogmotsvarigheter (externa alias samt uttryckliga LDraw-alias
och flyttar) normaliseras till ett kanoniskt LDraw-ID för lager och BOM.
Till exempel använder 3023, 3023b och bricklink:3023 samma lagerpost när färgen
är densamma. Dubbla rader för samma kanoniska del och färg avvisas, även med
olika alias; summera avsiktligt antalen före anropet. Olika färger har separata
saldon. `allowed_parts` behåller sin tidigare exakta ID-semantik och kan
begränsa urvalet ytterligare. MPD behåller befintliga delreferenser och poser.

`list_parts(color=4, minimum_quantity=2)` listar röda kombinationer med minst
två exemplar kvar. Utan färgfilter returneras en rad per kombination med
`color`, `canonical_part_id` och `quantity_remaining`; antalskrav gäller per
färg, aldrig summan över färger. I äldre delbaserade eller obegränsade modeller
finns ingen färginformation om tillgängligt lager; färgfiltret inskränker
därför inte dessa resultat.

Ange alltid önskad färg vid seed/sökning (standardfärg 16 saknar saldo i ett
fysiskt färglager). Enskild montering, symmetriska par och atomära del-/färgbyten
kontrollerar lagret; byten beräknas på hela slutmodellens nettosaldo.
`undo` frigör eller återställer motsvarande färgkombinationer.
`inspect_model` och `export_model` visar `inventory_mode: "color"` och
`inventory` med kanoniskt del-ID, färg, total, used och remaining; BOM
summerar per kanonisk del/färg. Webbsidan visar färgkoden i inventariet.
Tidigare snapshots behåller exakt delbaserat lager och läses utan migrering.
Nya snapshots sparar explicit färglager som JSON-rader i befintlig PostgreSQL
JSONB-kolumn; ingen ny databastabell eller extern tjänst behövs.

#### Konstruktionsområden och reserverade volymer

Definiera först modellens semantiska ram med `set_model_frame`.
`set_construction_space(model_id, expected_revision, space)` ersätter
därefter hela modellens uppsättning rumsliga krav i en atomär revision.
Exempel för en originalmodell, mått i LDU (20 LDU per stud):

```json
{
  "envelope": [[-60, -8, -100], [60, 80, 100]],
  "reserved": [
    {"name": "driver", "bounds_frame_ldu": [[-20, 24, -20], [20, 60, 20]]}
  ],
  "regions": [
    {"name": "front", "bounds_frame_ldu": [[-60, -8, 40], [60, 50, 100]]}
  ]
}
```

Alla boxar anges i modellramens `[right, up, forward]` som
`[min,max]`, med positiv utsträckning i alla tre dimensioner.
Högst 32 reserverade volymer och 32 namngivna områden, med unika
namn (ASCII-bokstäver, siffror, bindestreck och understreck).

- `envelope` (valfri) kräver att hela delens transformerade bounding box
  ryms i modellens bygggräns.
- `reserved` (valfri) kräver att ingen dels box överlappar skyddade volymer.
  Gränskontakt tillåts med tolerans 0,001 LDU.
- `regions` (valfri) är namngivna, riktade byggområden.
  Ange `construction_region: "front"` i `find_placements`,
  `diagnose_placement`, `find_construction_options` / `find_build_steps`
  (i `placement`) eller i en exakt `build_step`-rad för att kräva
  full inneslutning i området. Områden är inte globala förbud; en
  region är ett krav på just den angivna placeringen, inte permanent
  medlemskap för framtida flyttningar.

Globala krav kontrolleras för seed, singel/spegelpar, kombinerad sökning,
atomära byggmoment, delmodellmontering och korrigering (inklusive
ersättning och snap). En delmodell skapas i sin egen ram utan
huvudmodellens policy; huvudmodellens policy gäller vid montering.
Sökresultat redovisar `outside_construction_envelope`,
`reserved_volume_overlap`, `outside_construction_region` eller
`construction_bounds_unknown` när relevant. För exakt diagnos anges
även volymnamn vid reservation/region. Sökning med aktiv policy har
begränsat antal poseförslag; en ofullständig sökning bevisar inte
att en lösning saknas.

En ny policy som skulle strida mot redan monterade delar avvisas
med antal överträdelser och högst 16 instansdiagnoser. Modellen och
revisionen förblir oförändrade. Skicka `space: null` för att rensa
kraven (t.ex. inför byte av modellram eller uttrycklig omplanering).
Ändring ogiltigförklarar tidigare placerings-ID:n och tidigare edit-undo.
Identisk policy är en no-op. `inspect_model` visar den aktiva policyn;
den lagras i befintliga modellsnapshots och följer med vid duplicering
utan ny databastabell. Äldre modeller saknar policy och beter sig som förut.

Verifieringen använder fulla LDraw-bounds som en axeljusterad box,
inte exakt solidvolym: vinklade/ihåliga delar kan därför avvisas
konservativt, och approximerade gjutvarianter är fortfarande ungefärliga.
Okända bounds tillåts inte vid hårt rumsligt krav. Ingen garanti om
fysisk hållfasthet, rörelse/monteringsväg, symmetri, eller att alla
namngivna områden fylls. Ingen automatisk planering av volymer,
3D-överlägg eller separat webbformulär i detta steg.

#### Kombinerat del- och placeringsval

`find_construction_options(model_id, expected_revision, part, placement, limit=8, budget=...)`
söker efter en del **och** en användbar pose i samma anrop. Klienten
anger strukturerade krav, till exempel:

```json
{
  "part": {
    "category": "Plate",
    "color": 4,
    "required_connections": ["underside_stud_socket"],
    "max_size_ldu": [40, 20, 40]
  },
  "placement": {
    "anchor_id": "<instance_id>",
    "position_ldu": [10, -8, 10],
    "quarter_turns": [0, 2]
  },
  "limit": 4
}
```

Ange modell-ID och aktuell revision utöver exemplet. Delurvalet stöder även
exakt `part_id` eller `query`, minsta storlek, horisontell rotation vid
storleksjämförelse och minsta kvarvarande antal. Vid obegränsat lager utan
tillåtelselista krävs part_id, query eller category. I färgbundet lager
prövas enbart tillgängliga del-/färgrader; vid äldre färgobundet lager
används angiven färg eller LDraw-färg 16. Placeringen stöder samma
råa och semantiska positionskrav, ankare, relativa villkor och
preferenser som singelsökningen.

Resultatet innehåller verifierade del-/färgkombinationer, poser,
kontakter, kvarvarande antal, placerings-ID:n och sökdiagnostik.
Använd `preview_placements` för bild eller `add_part` för att montera
ett valt placerings-ID vid samma revision (lager och pose kontrolleras
på nytt); exakta poser kan också användas i `build_step`. Sökningen
ändrar inte modellen eller lagret.

Standardbudgeten är 12 del-/färgrader (max 24), 1 024 råa katalograder
(max 4 096), 8 192 genererade poseförslag (max 16 384) och 256 mekaniska
kontroller (max 256), delad över alla part-/färgalternativ. Detta är
antal operationer, inte en tidsgräns. `limit` begränsar svaret till
1–16 alternativ. `complete=false` och `search.truncation_reasons`
visar om sökningen eller resultatuppsättningen begränsats; en tom
ofullständig sökning betyder inte att ingen lösning finns. Resultat
är verifierade slutposer, inte verifierad fysisk monteringsväg eller
globalt optimala val. Verktyget tolkar inte fri text eller PDF och
söker efter **en** del åt gången.

#### Atomärt byggmoment med exakta poser

`build_step(model_id, expected_revision, parts, dry_run=true)` validerar
1–16 delar i monteringsordning i en privat temporär modell. Ange en unik
lokal `ref`, `part_id`, färg och exakt `position_ldu` eller
`position_frame_ldu`. Rotationen kan uttryckas med `rotation_ldraw`,
`quarter_turns` eller `quarter_turns_frame` (standard rå identitet).
`anchor_id` kräver kontakt med en redan monterad instans; `anchor_ref`
kräver kontakt med en tidigare del i samma moment. En tom modell börjar
med seed vid rått origo och identitetsrotation.

`dry_run=true` (standard) returnerar verifierade poser och lokala
kontaktreferenser utan ändring. `dry_run=false` verifierar på nytt och
committar allt i en revision, returnerar faktiska instans-ID:n och
grupperar delarna i ett MPD STEP. Ett fel i någon del lämnar hela modellen
oförändrad. `undo` ångrar det senaste byggmomentet som en enhet; tidigare
singelplaceringar behåller sitt beteende. Samma färg-/lager- och
slutposevalidering gäller som för singelplaceringar. Befintligt
`preview_model` kan visa den monterade revisionen. Verktyget söker
ännu inte efter delar eller alternativa placeringsposer och verifierar
inte fysisk monteringsväg.

#### Sök och förhandsvisa ett helt byggmoment

`find_build_steps(model_id, expected_revision, parts, limit=2, budget=...)`
söker efter 1–8 delar i angiven monteringsordning. Varje rad är antingen
en exakt `build_step`-rad eller en rad med unik `ref`, `part` (samma
delurval som find_construction_options), valfri `placement` och
`anchor_ref` till en tidigare rad. Vanligt `anchor_id` refererar
i stället till ett redan monterat objekt. Relativa constraints kan
använda `reference_id: "ref:bas"` för en tidigare lokal rad. En tom
modell kräver en exakt seed som första stegdel.

Exempel på en sökt del följd av en känd del (rå LDraw-position):

```json
[
  {
    "ref": "bas",
    "part": {"category": "Plate", "color": 4},
    "placement": {"anchor_id": "<instance_id>", "quarter_turns": [0]}
  },
  {
    "ref": "ovre",
    "part": {"part_id": "3024", "color": 4},
    "anchor_ref": "bas",
    "placement": {"quarter_turns": [0]}
  }
]
```

Motorn försöker de rankade valen sekventiellt, i privata modeller
med aktuellt lager och spatialindex, och backar om senare krav inte
kan uppfyllas. Resultatets `alternatives[].parts` är kompletta,
exakta byggsteg i samma revision, inte individuella placerings-ID:n.
Förhandsvisa upp till fyra sådana parts-arrayer med
`preview_build_steps(model_id, expected_revision, alternatives)`
(PNG med gemensam kamera/skala, upp till två vyer). Använd vald array
som `parts` i `build_step(dry_run=false)` för atomär commit;
motorn återvaliderar lager, exakta poser och kontakter. Ingen
reservation, modelländring eller sökkandidatcache skapas av sökningen.

Standardbudgeten delas mellan alla sökgrenar: 64 noder, 6 returnerade
lokala alternativ per söknod, 48 prövade del-/färgrader, 4 096
katalograder, 16 384 poseförslag och 256 mekaniska kontroller
(inklusive debitering per exakt poseförsök). Maxvärden är
128/16/96/16 384/65 536/1 024. `limit` är 1–4 kompletta
alternativ. `complete=false` betyder begränsad sökning/resultat;
`search.truncation_reasons` namnger begränsningen. Ett tomt svar
med `no_verified_step` är inte bevis på fysisk omöjlighet, särskilt
om `rejected` innehåller okänd geometri. Sökningen är avgränsad
och garanterar inte globalt bästa lösning eller fysisk monteringsväg.

#### Bygg och montera delmodeller

`create_submodel(model_id, expected_revision, name)` skapar ett separat
utkast med en kopia av huvudmodellens kvarvarande lager, inte en reservation.
Bygg utkastet med ordinarie MCP-verktyg och dess eget modell-ID/revision.
`find_submodel_placements` söker en rigid placering i huvudmodellen med
båda modellernas revisioner och ankarinstanser. `preview_placements`
visar hela gruppen och `add_submodel` monterar den atomärt efter
lager-, kontakt- och kollisionskontroll. Fysiska delar förbrukas först då.
Utkastet är oberoende och kan återanvändas om lagret räcker.
MPD-export bevarar gruppens egna byggsteg i separat FILE; inspektion
visar grupp- och del-ID:n. Undo av senaste gruppmontering återför
hela gruppens lager. `transform_submodel` flyttar eller roterar den
monterade gruppen rigidt runt hela gruppens geometriska centrum som standard; `preview_submodel_transform`
visar det validerade resultatet innan ändring. `detach_submodel` tar
bort hela gruppen och återför dess lager, endast om kvarvarande
modell fortfarande är mekaniskt sammanhängande. Båda stöder
`dry_run` och kan ångras med `undo`. Källa/utkast ändras inte vid
demontering. En misslyckad ren rotation kan ge närliggande verifierade
`suggested_transform` eller `suggested_alternatives`. Med explicit
`snap: {"axes":["right","up","forward"]}` kan hela gruppen förskjutas
rigidt till närmaste verifierade läge; likvärdiga alternativ kräver val
och ofullständig sökning ändrar inget. Ingen individuell snap eller
flytt av andra delar. En monterad grupp kan innehålla andra delmodeller; hela trädet
kopieras med nya ID:n och behålls i MPD. I `inspect_model` anger
`parent_submodel_id` den omslutande gruppen, och gruppens `instance_ids`
inkluderar alla undergrupper. 1–32 fysiska delar inklusive undergrupper
per monterad grupp, högst 31 monterade nivåer.
Se [delmodellens kontrakt och vägval](docs/submodels.md).

#### Identifiera delar och importera en dellista

`resolve_inventory(rows=[...])` är ett läsverktyg utan modell-ID. Angivna ID:n
tolkas **endast inom vald källa** (ingen gissning baserat på antal siffror).
Varje rad har `source`, `id` (sträng), `quantity` och vid behov `color`
(fysisk LDraw-färgkod). Exempel:

```json
{"rows":[
  {"source":"element","id":"302301","quantity":2},
  {"source":"ldraw","id":"3020.dat","color":4,"quantity":1},
  {"source":"bricklink","id":"3010pb332","color":15,"quantity":2}
]}
```

Alternativt kan hela setets lager hämtas direkt, utan att läsa PDF-listan:

```json
{"set_number":"60383"}
```

Ange exakt en av `rows` eller `set_number`. Setuppslaget använder senaste
lokala inventeringsversion, inkluderar minifigurdelar och delset, bevarar
antal per Rebrickable-del/färg och använder samma LDraw-identitets- och
färgregler som CSV-elementuppslag. Lösta kanoniska alias summeras per färg
endast för setbaserade källrader (inte manuellt inmatade dubletter).
Max 2048 unika del/färgkombinationer per set och för gjutformsuppslag. Svaret inkluderar setversioner och källrader med
`set_evidence`; `unmapped_set_color`, `unresolved_set_part` och
`catalog_changed` är explicita felstatusar. `ready_to_create=true` ger ett användbart ändligt lager även om
`complete=false`; använd dess `color_inventory` direkt i `create_model`. Reservdelar
inkluderas endast med `include_spares:true`.

Täckningsanalys av explicit element-ID använder också CSV-katalogen.
Setanalysen fortsätter att summera per deltyp och redovisa ungefärliga
geometrireferenser separat.

- `ldraw`: exakt fil-ID (valfritt .dat). Motsvarande alias/flyttar normaliseras
  till den kanoniska lageridentiteten.
- `design`: exakta numeriska LDraw-ID:n enligt LDraws namnspecifikation,
  plus uttryckliga numeriska LEGO-nyckelord i LDraw-headern. Detta är inte en
  fullständig officiell Design ID-katalog. Ingen suffix- eller mönstergissning.
- `bricklink`, `rebrickable`: exakta nyckelord från LDraw; även
  kända men ej stödda alternativa träffar räknas vid tvetydighet.
- `element`: primärt den lokalt importerade Rebrickable CSV-katalogen
  (`elements` + `colors`), utan API-anrop. Exakta LDraw-nyckelord och
  källbelagda design-ID:n matchas; saknat design-ID kan kompletteras
  från andra element av exakt samma del och färg vid entydigt belägg.
  Färg översätts via entydigt LDraw-färgnamn och transparens, aldrig via
  lika numerisk kod eller RGB-likhet. Dokumenterade namnvarianter som
  Vibrant Yellow → Neon Yellow tillåts. Motstridig angiven LDraw-färg
  avvisas. Den lilla versionshanterade `element_ids.json` används som
  fallback endast när CSV-posten saknas eller katalogen inte är tillgänglig.
  Svaret redovisar katalogstatus, importtid och källbelägg.

Svaret bevarar ursprunglig rad, antal, källbelägg, matchande fil-ID:n och status:
`resolved`, `unknown_id`, `ambiguous_id`, `unsupported_part`,
`missing_color`, `color_conflict`, `invalid_color`,
`unmapped_element_color`, `unresolved_element_part` eller
`duplicate_combination`. Max 256 manuellt angivna rader per anrop. Två manuella rader för samma
kanoniska del/färg markeras båda som dublett; om de faktiskt avser olika
fysiska exemplar, slå ihop antal avsiktligt. Standard är `allow_partial_inventory:true` och `allow_mold_references:true`.
Vid partiell upplösning innehåller lagret endast accepterade rader,
`inventory_summary` visar rad- och antalssummor och `omitted_rows` listar
utelämnade rader med orsak. `complete` är fortfarande false om något saknas.
Ingen användbar positiv delmängd, ändrad katalogversion eller blockerat
partiellt läge ger null; använd aldrig obegränsat lager som fallback.
Strikt läge: sätt båda flaggorna till false. Ingen modell skapas eller ändras
av uppslagningen.

**Approximativt geometriskt stöd som standard.** `resolve_inventory` har
`allow_mold_references: true` som standard för att tillåta direkta Rebrickable M-relationer
när originalets geometri saknas, även för CSV-baserade element-ID:n.
Samma flagga tillåter en unik direkt namngiven kanonisk LDraw-geometri
i en Rebrickable-dels designfamilj när minst ett design-ID saknar LDraw-geometri.
Samtliga tillgängliga designreferenser över alla färger måste peka på samma
geometri; även uttryckliga Rebrickable-nyckelord måste överensstämma.
Ingen gissning utifrån enbart lika delnummer, ingen vald geometri vid
konflikt. Belägget `rebrickable_design_variant_reference` sparas som
approximativ geometri med separat fysisk lageridentitet.
En entydig direkt Rebrickable P-relation till en otryckt grunddel kan
också användas om tryckvariantens egna LDraw-referenser saknas.
Grunddelens explicita Rebrickable- och tillgängliga designreferenser över
alla färger måste peka på en enda stödd geometri eller uppfylla den särskilda
regeln för äldre designreferenser nedan. Flera tryckföräldrar eller en
tryckkedja godtas inte.
Belägget `rebrickable_print_parent` innehåller `rendered_decoration: omitted`.
Förhandsvisning och MPD visar **den otryckta grunddelen**, inte originaltrycket;
förhandsvisningens metadata anger antal synliga delar utan originaldekor.
Originalets ID, färg och antal bevaras i motorns BOM.
För tidigare olösta CSV-rader kan en direkt namngiven native gjutvariant
användas när alla motstridiga designreferenser är LDraw-alias eller flyttade
delnummer, var och en styrkt av en direkt M-relation inom samma kategori
och en särskiljande variantbeskrivning. Regeln omfattar minifigurhuvudets
studtyp, rundhörnade panelers väggtjocklek och plattor med horisontella
clips. Den gäller även P-grunddelar och sparar belägget
`rebrickable_legacy_variant_reference` (för P som underordnat belägg).
Motstridiga direkta native-ID:n eller explicita Rebrickable-referenser
åsidosätts inte. Tidigare exakt lösta rader, strikt läge och Coverage ändras
inte; belägget är fortfarande approximativt.
Äldre färgkodade sammansättningar kan också ge modellbundna
`rebrickable_colour_assembly_reference` för ratt med fast svart rattdel
och standardhöft med ben i samma färg. Kräver entydig fysisk färg-wrapper,
stödd modern rigid geometri och källbelagd komponent- och färgstruktur.
Rattens fasta färg bevaras, benens och höftens färg måste matcha den
fysiska källfärgen (annars `assembly_color_conflict`); samma spärr gäller
vid modellskapande. Detta stöd är inte artikulation, flexibla delar eller
godtycklig rekonstruktion av flerfärgade/tryckta minifigurdelar.
Rader med status `resolved_approximate`
kan ingå i både komplett och partiell import. Använd svarets
`color_inventory` i `create_model` när `ready_to_create=true`. Vid ändligt
färglager tillåts referenser som standard; sätt `allow_mold_references:false`
för strikt modellskapande. Exempelvis kan
`rebrickable:67688` använda 4488 som LDraw-geometri. Använd det returnerade
original-ID:t vid placering, inte 4488. Den lokala katalogen kontrolleras
på nytt vid skapande, och referensen sparas med modellen. Exakta delar
och andra gjutvarianter har fortsatt separat lager per färg. Webb/MCP
visar referensen; MPD använder den tillgängliga .dat-filen och ett
provenienskommando för varje approximerad del. Motorns BOM behåller
original-ID; en fristående MPD-läsares dellista kan visa referensnumret.
Fysisk passform är inte verifierad. `preview_part` kan ta modell-ID för
att visa den modellbundna referensen. Exakt lösta rader behåller företräde. Se [modellbyggande med gjutformsreferenser](docs/mold-build-inventory.md).

**Källor och begränsningar (2026-12-19):** [LDraws delnummerstandard](https://www.ldraw.org/part-number-spec.html)
skiljer design- och Element ID; LDraw har ingen generell färgspecifik
Element ID-tabell. Den lilla initiala mappningen bygger på standardens
exempel samt individuellt verifierade del-/färgfakta från LEGO Pick a Brick
(käll-URL per rad). LEGO-färgnamn översätts via LEGOID-kommentarerna i
LDraws LDConfig.ldr. LDraws metadata och licensattribution levereras genom
befintligt bibliotek ([licensinformation](https://library.ldraw.org/documentation/licenses-and-legal/legal-information)).
Rebrickables CSV-snapshot är valfri, lokalt importerad installationsdata för
read-only Coverage. För modellimport kommer BrickLink/Rebrickable-korsreferenser
fortfarande enbart från LDraw; den versionshanterade Element ID-tabellen för
modellimport är avsiktligt liten. Ingen Rebrickable-data paketeras eller
vidaredistribueras här; separat rätt till redistribution har inte fastställts.

`preview_catalog_parts(model_id, query="", category=null, color=null,
minimum_quantity=null, limit=6, offset=0, view="isometric")` återanvänder
katalogsökningen med modellens urval och lager. Svaret är en numrerad PNG
och JSON med samma rader och nummer/position. Varje del visas i sin egen
skala; använd `size_ldu` för dimensioner och `preview_part` för att
undersöka orientering/kopplingar. Saknad visningsgeometri markeras som
`preview_available=false` utan att flytta numreringen. En tom sida har
bara metadata. Inget anrop monterar delar eller ändrar revisionen.

### Placera relativt en befintlig del

`inspect_model(include_geometry=true)` visar varje dels lokala och globala LDraw-gränser samt positionerna för identifierade toppstuds i delens lokala koordinater. Fältet `anchor_top_regions_available` visar om instansen kan användas som referens för en toppregion.

`find_placements` tar `anchor_top_region` när `anchor_id` anges. Välj `center`, `min_x`, `max_x`, `min_z`, `max_z` eller ett hörn som `min_x_max_z`. Namnen avser den befintliga delens lokala X/Z-axlar, även när den har vridits i modellen. Motorn kräver en verifierad toppstudskoppling till ankaret. I en kant- eller hörnplacering ska den nya delens lokala projektion ligga kant i kant med de angivna gränserna, inom ankarens X/Z-gränser. En centrumplacering kräver centrerad projektion på båda axlarna. Motorn föredrar placeringar närmare mitten längs en vald kant och använder antalet verifierade kontakter som nästa kriterium. `anchor_alignment` redovisar lokalt läge, relativt kvartsvarv och avståndet till centrum för rangordningen.

Ange vid behov `anchor_quarter_turns` för tillåtna kvartsvarv relativt ankaret. Relativa villkor kan kombineras med befintliga modellglobala filter. De relativa villkoren kräver ett upprätt ankare med ett kvartsvarv i modellen. Geometrin bygger på delarnas LDraw-gränser, så ett överhäng eller en separat monteringsyta inuti en oregelbunden del kan kräva precisionsfiltren.

I 60312 kan den bruna klossen sökas på den vridna orange plattan med `anchor_top_region="max_x"` och `anchor_quarter_turns=[3]`. Med samma chassi och plattor gav sökning enbart med ankare 36 kandidater. Den relativa sökningen gav en kandidat på samma position och orientering som DEV-028:s absoluta filter, med samma mekaniska kontroller. Båda preciserade sökningarna använder ett placeringsanrop.

### Sök och montera ett speglat delpar

Ange `part_id` och `anchor_id` i `find_symmetric_placements`. Motorn placerar två exemplar av samma del och färg på motsatta sidor om ankarens lokala X=0- eller Z=0-plan. `anchor_end` rangordnar mot `min` eller `max` längs den andra axeln. `negative_quarter_turns` kan begränsa orienteringen på den negativa sidan i ankarens koordinater. Båda delarna måste ha verifierad kontakt med ankaret, vara fria från resten av modellen och ha plats samtidigt.

När en modellreferensram har definierats kan `find_symmetric_placements` i stället
använda `mirror_plane_frame: "right"` (höger=0, längsgående symmetriplan) eller
`"forward"` (framåt=0, tvärgående symmetriplan). Planet går genom referensramens
origo även om det är förskjutet eller axlarna har vridits. Ange `anchor_id` för
kontaktankaret på den negativa sidan och `positive_anchor_id` för ankaret på den
positiva sidan (utelämnas om samma ankare används). Speglingen gäller delarnas
origo, inte ankarens origo; ankarna behöver inte själva vara speglade. Exempel:

```json
{"part_id":"30413","anchor_id":"left_panel_support",
 "positive_anchor_id":"right_panel_support","mirror_plane_frame":"right",
 "negative_quarter_turns":[1],"color":15,
 "negative_constraints":{"relations":[
   {"reference_id":"left_panel_support","axis":"right","offset_ldu":10},
   {"reference_id":"left_panel_support","axis":"forward","offset_ldu":0}]}}
```

I detta läge ska `mirror_axis` utelämnas. `negative_quarter_turns` avser den
ramrelativa LDraw-orienteringen precis som `quarter_turns_frame` och `anchor_end`
rangordnar längs den andra semantiska axeln (framåt eller höger). Ange även
`negative_constraints` med samma strukturerade villkor som `find_placements`
för att begränsa den negativa delens position (t.ex. 10 LDU inåt från sitt ankare)
innan motorn speglar den. Uppfyllda villkor redovisas per par. Varje kandidat
anger vilket ankare respektive del måste ha kontakt med samt verifierade kontakter.
Båda delarna valideras tillsammans mot hela modellen; samma revisionsbundna
`pair_id`, lagerkontroll, `preview_placements` och `add_placement_pair` används.
Det äldre ankarlokala läget med `mirror_axis` (standard x) är oförändrat.

Motorn härleder delens möjliga spegelaxlar från hörnpunkterna i komplett LDraw-geometri och använder rotationsmatriser med positiv determinant. Det intygar speglingen av hörnpunkterna. Dekorationer och hållfasthet ingår inte i kontrollen. Om ingen lokal spegelaxel kan härledas returneras `no_verified_local_mirror_axis` med `complete: false`.

`add_placement_pair` tillämpar ett valt `pair_id` vid samma modellrevision. Båda delarna läggs till atomärt i en revision, anger två instans-ID:n och exporteras som individuella steg. Det befintliga verktyget `undo` tar bort den senast monterade delen. MCP-provet monterar ett par hjulhus över vardera hjulaxeln på 60312-chassit efter att hjulen och däcken har monterats, samt två sidopaneler på separata fästen med 10 LDU indrag från den negativa sidans ankare. Det provar även att två individuellt giltiga placeringar avvisas som par när de kolliderar med varandra.

För slopes vars undersideskopplingar bara beskriver rörens centrum kan motorn också känna igen studrader mellan rören och ytterväggarna. Den utgår från delens studrutnät och kräver en öppen infart, en anliggningsyta och omslutande kontakter i meshen. MCP-provet monterar sidomodulerna från steg 7 i 60312 på chassit och provar även `72454` med samma regel.

För `Wedge` kompletteras även redan delvis identifierade undersidesrader på
den nedersta monteringsnivån med geometriskt verifierade partiella studfästen.
Samma kontroll av fri studinfart, anliggningsyta och omslutande kontakter används;
ett tomt hålrum utan gripytor blir inte ett fäste. Inga befintliga fästen tas bort.
Regressionen monterar taket `45677` över båda vindrutorna `57783` från steg 36
i 60312, inklusive ljusrampen, och provar kompletterade fästen på `43712`,
`41747` och `41748` samt negativa fall. Slutlig kollision och monteringskontakt
kontrolleras fortfarande av samma validator.

Vid en rapporterad solidkollision för ett exakt matchat stud/anti-stud-par
kan motorn dessutom korrigera felaktig voxelfyllnad i det avsedda studhålrummet.
Endast volymceller inom den normala studens cylindriska infart (höjd 4 LDU)
prövas. LDraws fullständiga mesh måste visa fri väg ut längs infarten vid
cellens centrum och fyra hörnprover; övrig geometri behålls och samma
solidkollision beräknas igen. Korrigeringen är lokal för det aktuella paret,
ändrar inga kopplingar och sänker inte kollisionskraven. Regressionen monterar
motorblocket `50943` från steg 38 i 60312 på `3002`, samt hjulhuset
`18974` på en stud; verklig kollision avvisas även vid ett exakt centrumfäste.

Placeringssökningen använder FormBlocks kompatibilitetsregler för en rak axel i ett kryssaxelhål eller ett kompatibelt runt hål. Motorn söker längs axeln och kontrollerar plats och kollision för slutposen. Pinnar kan monteras i runda pinnhål. FormBlocks kopplingsregler används för passning, läge och upptagning. Clips kan dela en stång när FormBlocks hittar separata lediga segment. Motorn söker slutpositioner på flera punkter längs stången och rapporterar clipskontakten separat. Ledens rörelseomfång är oprövat. MCP redovisar även stud-, axel- och pinnkontakt var för sig. Färg är en LDraw-kod för den digitala modellen. Kontrollen omfattar slutpositionen. Fysisk passform, rullning och andra typer av hjulpinnar återstår att verifiera.

Klickgångjärn i `Hinge` använder FormBlocks kompatibla gångjärnshalvor och LDraw-primitivernas explicita klicktänder. Motorn föreslår och kontrollerar stödda vinkellägen var för sig. `hinge_angles_deg` redovisar öppningsvinkeln mellan halvorna, där 180° betyder att de ligger platt åt varsitt håll. För varianter där tänderna bara finns som inlinad geometri kan motorn sakna verifierade klicklägen. Fysisk passform och rörelsen mellan lägena är oprövade.

### Visuell modellinspektion via MCP

`preview_model(model_id, expected_revision, view="isometric")` returnerar ett riktigt MCP-bildblock (`image/png`) och ett textblock med modell-ID, revision, kameravinkel och bildstorlek. Använd verktyget efter betydelsefulla byggsteg för att kontrollera modellen visuellt, utan LEGO Renderer eller Modal. Bilden är normalt 640 × 400 pixlar; vid beräkningsgränsen provas 320 × 200. Om även det överskrider gränsen rapporteras ett fel.

Välj `isometric`, `opposite`, `top`, `bottom`, `positive_x`, `negative_x`, `positive_z` eller `negative_z`. Axelvyerna betraktas från respektive LDraw-axel; `top` betraktas från negativ Y. Verktyget är läsande, ägarisolerat och revisionsbundet och återanvänder webbportalens begränsade cache med separata nycklar för vy och upplösning. Raka vyer markerar djupskillnader så att exempelvis studsarna kan urskiljas. PNG-visningen är enkel och kan dölja delar bakom andra; den är inte bevis på fysisk byggbarhet. Använd även `inspect_model` vid behov. MCP-klienten behöver stödja bildblock för att LLM ska kunna analysera bilden.

**MCP-svarskontrakt för samtliga preview-verktyg:** första innehållsblocket
är JSON-metadata som text, därefter följer noll, ett eller flera riktiga
MCP-bildblock (`type=image`, `mimeType=image/png`). Standard-MCP
heter `content`; vissa klientwrappers (t.ex. modellbyggarens) exponerar
samma block som `content_items`. Leta efter bildblock efter typ, inte
enbart i ett förmodat fält eller i `structuredContent`. Ingen duplicerad
base64 i metadata. `image_count` anger antalet bildblock som servern
skickar; `image_mime_type` är `image/png` eller null om inga bilder
emitteras. `image_number` är ettbaserat bland bildblocken där det finns
flera vyer. En positiv count bevisar inte att klienten faktiskt kan se
bilden. Läs de faktiska bildblocken före visuell verifiering; vid saknad
bild, prova en enskild vy och rapportera kvarstående visuell kontroll
om klienten fortfarande inte visar bildinnehåll. Tom katalog eller
ogiltiga transformationsalternativ kan legitimt ge count 0.

**Fokuserad inspektion:** ange `views=["top","front"]` (max två) och valfri `selection`:
```json
{"highlight_recent":2,"highlight_instance_ids":[],"hide_instance_ids":[],
 "focus_bounds_ldu":[[-40,-80,-100],[40,0,100]],"show_connectors":true}
```
Högst 16 markerade instanser (explicit ID och/eller sist monterade i byggordning) får
rosa geometri och numrerade x-ray-etiketter med linjer. Metadata mappar nummer till
instans-ID och verklig färg; cyan punkter visar upp till 128 kända kopplingscentrum
för markerade delar (position/axel i LDraw-koordinater). Högst 64 uttryckligt valda
instanser kan döljas visuellt. Fokus väljer hela delar vars mekaniska bounds
överlappar området, inte ett geometriskt snitt; saknade bounds redovisas.
Hårda placeringskrav/validering påverkas aldrig. Markeringar är inte djupkontrollerade.
Vald men dold/utanför fokus avvisas. Den vanliga enkelvyn och dess cache är oförändrade
för äldre anrop. PNG visar närmaste transparenta ytan mot bakomliggande opak geometri
utifrån LDraws alfa; ingen skiktad transparens, brytning eller materialfysik.
WebGL-vyn är fortsatt opak. Rosa/grå markering åsidosätter materialfärgen.

`inspect_model` kan begränsas med `instance_ids` (max 64), `bounds_ldu`,
`limit` (1–128, normalt 64 vid filtrering), `offset` och `expected_revision`.
Svaret anger antal träffar, sidinformation och okända bounds; inventory avser hela modellen.
Omodifierat anrop behåller tidigare svar.

### Jämför placeringskandidater före montering

`preview_placements(model_id, expected_revision, placement_ids, views=["isometric", "top"])`
visar 1–4 redan godkända kandidater (även pair-ID från symmetrisökningen), med högst två kameravyer.
Varje vy returneras som ett MCP PNG-bildblock med numrerade rutor à 480 × 300 pixlar och samma
kamera, skala och utsnitt för alla alternativ. Metadata mappar rutans nummer och position till
placement-ID, typ, LDraw-positioner, orientering och verklig färg. Nya delar är rosa och befintliga
nedtonade i grått; sätt `highlight_new_parts=false` eller `dim_existing_parts=false` för originalfärg.
Kandidaterna jämförs separat mot samma oförändrade modell, inte som en gemensam montering.
Välj sedan en kandidat med `add_part` eller `add_placement_pair`. Verktyget ändrar inte revision,
inventory eller kandidater. Okända, inaktuella eller duplicerade ID:n avvisas. Vid alltför komplex
geometri rapporteras ett fel; en förhandsvisning är inte en fysisk byggbarhetskontroll.

Samma `selection` kan användas för kandidatjämförelsen. Nya kandidatdelar
förblir synliga även utanför fokusområdet; cyan kopplingscentrum kan visas och
temporära kandidatmarkörer mappas till kandidatens delnummer i metadata. Inget
temporärt ID är en monterad instans.

`preview_transforms(model_id, expected_revision, alternatives, views)` jämför upp till
fyra oberoende listor med samma `PartTransform`-parametrar som `transform_parts`.
Endast giltiga dry-run-alternativ visas, med verkliga validerade slutposer och
markerade ändrade instanser. Ogiltiga/tvetydiga alternativ returnerar diagnostik
utan bild. Numren motsvarar indataordningen även om alternativ saknas. Inget
sparas; välj ett alternativ och anropa `transform_parts` med aktuell revision.
Vid `seed_part`, `add_part` och `add_placement_pair` ger valfritt
`include_change_summary=true` monterade ID:n, färg, pose och faktiska kontakter
i samma mutationssvar. Transformering och byte har redan ändringsrader.
Bildkontroll utförs separat för att ett renderingsfel aldrig ska maskera lyckad commit.

### Inspektera en del och dess orienteringar

`preview_part(part_id, color=16, quarter_turns=[0,1,2,3], views=["isometric"], show_connectors=false)`
visar en katalogdels verkliga LDraw-geometri i upp till fyra Y-rotationer och två kameravyer.
Rutorna märks med **quarter_turns 0–3**, samma värden som i `find_placements`, och använder gemensam
skala. Varje ruta har en lokal axeltriad (+X röd, +Y grön, +Z blå) som roterar med delen.
Med `show_connectors=true` markeras identifierade kopplingscentrum med cyan x-ray-punkter,
även om geometrin döljer dem. Metadata innehåller kopplingstyp, lokal position/axel och längd
för högst 128 markerade punkter; saknade uppgifter redovisas utan gissningar. Färg och tryck
från LDraw behålls. Verktyget läser katalogen utan modell-ID eller inventory och ändrar inget.
Detta visar delens geometri och identifierade gränssnitt, inte om en specifik montering är giltig.
Alternativt kan `rotations_ldraw` innehålla 1–4 explicita rotationsmatriser (även runt horisontella axlar);
rutorna numreras då 1–4 i indataordning i stället för quarter_turns.

### Modellens referensram

`set_model_frame(model_id, expected_revision, forward="-z", up="-y", right="+x", origin_ldu=[0,0,0])`
definierar en uttrycklig, valfri referensram med ortogonala signerade LDraw-axlar
(right × up = forward). Origo är en absolut LDraw-position. Koordinaterna i
`position_frame_ldu` är **[höger, upp, framåt]** i LDU, och det längsgående
symmetriplanet är höger=0. En stud är 20 LDU, en platta 8 och en kloss 24 LDU.
Befintliga modeller saknar ram tills den sätts; den sparas i samma modell-snapshot
och följer med vid duplicering. En ändrad ram ger ny revision och ogiltigförklarar
kandidater men flyttar inga delar. Samma ram är en no-op.

`find_placements` kan filtrera på `position_frame_ldu`,
`bounds_frame_ldu` och `quarter_turns_frame` (0–3 relativt ramens LDraw-nollorientering,
lokalt +X=höger, +Y=nedåt, +Z=bakåt). De kombineras med tidigare filter före
kontrollbudgeten. `inspect_model` och kandidatresultat visar båda koordinatsystemen.
`preview_model` och `preview_placements` visar R/U/F (röd/grön/blå)
och accepterar dessutom front/back/right/left/above/below som kamerariktningar.
Råa LDraw-vyer fungerar oförändrat; semantiska kameravyer byter riktning, inte
automatisk kamerarullning. Ramen ändrar inte den mekaniska validatorn.

### Strukturerade relativa placeringsvillkor

`find_placements` accepterar `constraints` efter att modellens referensram satts.
Alla villkor är hårda filter före den mekaniska kontrollbudgeten; tidigare filter
kan kombineras. `reference_id` är en monterad instans i samma modell och behöver
inte vara det ankare som den nya delen ska kopplas till. Upp till åtta relationer
kan anges, längs `right`, `up` eller `forward`. `moving_feature` och
`reference_feature` väljer `origin`, `min`, `max` eller `center`. Villkoret är
**rörliga delens koordinat − referensdelens koordinat = offset_ldu** med absolut
`tolerance_ldu` (standard 0,01 LDU). Positivt avstånd går i axelns positiva riktning.

Exempel: en tvärgående långsmal del med fyra studs fritt avstånd framåt från
en redan monterad del, och samma mittlinje i sidled:

```json
{"orientation":"transverse","relations":[
  {"reference_id":"existing_plate","axis":"forward","moving_feature":"min",
   "reference_feature":"max","offset_ldu":80,"tolerance_ldu":0.1},
  {"reference_id":"existing_plate","axis":"right","moving_feature":"center",
   "reference_feature":"center","offset_ldu":0}
]}
```

Använd `origin` på båda sidor för en förskjutning relativt delorigo (t.ex.
−20 LDU längs `forward` för en stud bakåt). Samma `min` eller `max` med
nollavstånd ger kantjustering. `orientation` väljer `longitudinal` (längre
utbredning framåt än åt höger) eller `transverse` (tvärtom); kvadratiska delar
matchar ingen av dem. För en specifik rotationsriktning använd `quarter_turns_frame`.

Geometrin är den transformerade fullständiga lokala LDraw-gränslådan,
inklusive utskjutande studs och annan geometri, projicerad på ramens axlar.
Det är exakt för gränslådan vid axelparallella rotationer, konservativt vid andra
vinklar; inte en separat beräkning av solid kropp utan studs. Avståndet gäller
projektion längs vald axel, inte närmaste euklidiska avstånd eller fysisk kontakt.
Kandidater visar `constraints` med faktisk förskjutning och avvikelse för varje
relation. `complete`, `filtered_out` och mekaniska `checks` behåller sin betydelse.
Befintlig rangordning och validator används oförändrat. Spegling med olika ankare
är ett separat kommande steg.

### Placeringsönskemål och sökdiagnostik

Använd `position_ldu` för råa LDraw-koordinater [x,y,z] och
`position_frame_ldu` för [höger, upp, framåt] i den uttryckligen satta
modellramen. `anchor_id` är den monterade instansens ID, inte delnumret.
Exakta positioner, intervall och `constraints` är fortfarande hårda filter.

I `find_placements`, och i `placement` för `find_construction_options`
och `find_build_steps`, kan osäkra koordinataxlar anges som null.
Exempelvis låter `position_ldu: [0,null,-80]` motorn bestämma
monteringshöjden från kopplingsgeometrin. Minst en koordinat måste vara
angiven. Exakta bygg-, diagnos- och transformationsanrop kräver fortfarande
fullständiga koordinater.

Ange hellre `preferred_position_ldu` eller `preferred_position_frame_ldu`
(en av dem, även med null-axlar) när positionen är en uppskattning. Motorn
prioriterar kortast avstånd mellan delorigo och önskade koordinater före
övriga mjuka önskemål, och anger `position_distance_ldu` i kandidaterna.
Oförändrade hårda filter, lager, konstruktionens reserverade volymer
och mekanisk validering gäller fortfarande.

Om en avslutad exakt originsökning i `find_placements` inte hittar
någon kandidat, försöker motorn också inom 24 LDU (ställ
`suggestion_radius_ldu` till 0 för att inaktivera, max 80). Endast ett
fullständigt originsfilter i rå- eller ramkoordinater kan lättas; alla
andra hårda filter behålls. `suggestions` är upp till tre verifierade
råd utan placement_id, med separat `suggestion_search` och
`relaxed_filter`. Sök om vald position innan montering. Den ordinarie
sökningen behåller sitt resultat och sin complete-status. Den rådgivande
sökningen är separat budgeterad (max 256 kontroller/16 384 förslag)
och körs inte per rad i de gemensamt budgeterade byggstegs- eller
delvalssökningarna.

När flera placeringar är möjliga kan `preferences` rangordna dem utan att
kräva att önskemålen uppfylls:

```json
{"preferences":{"orientation":"longitudinal","centered":true,"region":"front"}}
```

Ramen måste vara satt. Rangordningen använder den transformerade delens
gränslåda: önskad långaxel först, därefter avstånd från ramens mittlinje
(`right=0`) om `centered`, och sist delens centrum längst mot önskad
`region` (front/back/left/right). Lägre `preference_rank` är bättre,
jämfört lexikografiskt. En kvadratisk del kan fortfarande väljas även om
önskad långaxel saknas. Önskemålen prioriterar förslag **före** mekaniska
kontroller; kopplings- och kollisionskraven ändras inte. Utan önskemål
behålls den tidigare sökordningen.

Svaret innehåller `search` med `proposals_seen`, `filtered_by` (första
hårda filtret som avvisade respektive förslag), `checked`, `verified`,
budgetar och samtliga `truncation_reasons`. `rejected` räknar mekaniskt
underkända kontroller och `filtered_out` hårt bortfiltrerade förslag.
Max 256 mekaniska kontroller som tidigare; önskemål får dessutom
rangordna upp till 16 384 genererade förslag. `complete=false` kan bero
på `pose_budget`, `proposal_budget` eller `result_limit`. Ett tomt
resultat med `diagnostic=search_incomplete` är inte bevis för att delen
är omöjlig att montera. Begränsa sökningen med ett relevant ankare eller
ett hårt ramintervall och försök igen. `all_proposals_filtered` avser
hårda filter, `no_verified_placement` avser en avslutad sökning utan
verifierad placering. Sökningen ändrar inte monterade delar eller revision.

### Förklara en exakt placering utan att montera

`diagnose_placement` använder samma mekaniska validator som placeringssökning och montering.
Ange aktuell modellrevision, del, färg och exakt `position_ldu` (LDraw x/y/z) eller
`position_frame_ldu` (right/up/forward i modellens referensram). `rotation_ldraw`
är en explicit 3×3-rotationsmatris i LDraw-koordinater (standard: identitet).
Valfria ankare, rotations-/positionsgränser och relativa villkor fungerar som hårda krav.

Svaret skiljer på `valid` (samtliga krav inklusive inventarium), `mechanical_status`,
`collision_check`, `reasons` och `filtered_by`. Evidensen innehåller instans-ID,
kopplingsindex, kopplingstyper och positioner, eventuella blockerande kopplingar,
rått överlappsdjup/-volym och accepterade geometriska förfiningar. Rå överlappning
är inte alltid en slutlig kollision; konservativ slab-fallback eller saknade solider
redovisas som okänd verifierbarhet, inte verifierad fysisk kollision.
Kollisionskontrollen avslutas vid första blockerande paret och evidenslistorna
begränsas till 32 rader vardera. Kontrollen bevisar inte fysisk monteringsväg.

Vid ogiltig pose kan `suggestion_radius_ldu` (0–80) ge upp till tre verifierade
alternativ, rangordnade på avstånd och därefter orientering inom befintliga sökbudgetar.
`suggestion_search` anger filtrering, budget och eventuell avbruten sökning.
Alternativen har inga placerings-ID:n; sök vald pose på nytt innan montering.
Diagnostiken ändrar inte delar, revision, inventarium eller registrerade kandidater.

### Korrigera monterade delar utan att bygga om modellen

Använd `transform_parts(model_id, expected_revision, changes, dry_run=false)`.
Definiera först modellens referensram. Välj explicit upp till 16 distinkta
instans-ID:n från `inspect_model`. Varje del behåller ID, LDraw-del-ID, färg,
lagerantal och stegordning. Exempel på två individuella korrigeringar i ett anrop:

```json
{"changes":[
  {"instance_id":"steering_wheel","rotate_y_deg":180,"snap":{"axes":["right","up","forward"]}},
  {"instance_id":"seat","translate_studs":{"backward":1}}
],"dry_run":true}
```

Ange en signerad kvartsvridning (−270 till +270 grader) runt en av de
ramrelativa LDraw-axlarna: `rotate_x_deg` (**höger**), `rotate_y_deg`
(**nedåt**, oförändrad konvention) eller `rotate_z_deg` (**bakåt**).
Högst en axel får ha en vinkel skild från noll per ändring.
Standard för en enskild del är mitten av dess lokala geometriska
begränsningsbox (bounds från den faktiska referensgeometrin). Det undviker
att exempelvis en rundad 2×3-bit med origo en halv stud från mitten förskjuts
en hel stud vid 180° rotation. LDraw-origots koordinater kan ändras även
när bitens geometriska centrum är oförändrat. De returnerade ändringarna
redovisar `pivot_local_ldu`, `previous_pivot_position_ldu` och
`pivot_position_ldu` så klienten kan skilja dessa åt.
Med `pivot_local_ldu: [x,y,z]` kan du välja ett annat centrum i delens
**ursprungliga lokala LDraw-koordinater** (`[0,0,0]` för tidigare origo-beteende),
till exempel ett anti-stud-centrum från `preview_part(show_connectors=true)`.
Axeln är fortfarande ramrelativ, inte delrelativ. Välj den ramaxel som ligger
längs kopplingsaxeln när du vill vrida runt en befintlig stud. Positiv vinkel
följer högerhandsregeln runt den angivna axeln. Pivoten står still i modellen
under rotationen, vilket kan flytta delens origo. Den är en geometrisk punkt,
inte en ny kontakt eller ett undantag från mekanisk validering.

```json
{"changes":[{"instance_id":"side_light","rotate_z_deg":90,
             "pivot_local_ldu":[-10,8,0]}],"dry_run":true}
```

Delen roteras först och förskjuts sedan. `translate_studs` anger icke-negativa
horisontella avstånd i `right`, `left`, `forward`, `backward` (20 LDU per stud).
Använd alternativt `translate_frame_ldu: [right, up, forward]` för signerade
LDU-avstånd, inklusive höjd (8 LDU per platthöjd). Blanda inte de två
förskjutningsalternativen i samma ändring. Gräns per axel är 20 000 LDU.
Modellens referensram och dess origo flyttas inte.

Motorn bygger ett separat rumsindex för slutläget i ursprunglig byggordning.
Från den tidigaste korrigerade delen kontrolleras även alla efterföljande delar
med befintlig mekanisk validator, inklusive kontakterna till tidigare delar och
kollisioner. Det innebär att en geometriskt sammanhängande modell som kräver
ändrad byggordning kan avvisas; motorn intygar inte en fysisk monteringsväg.
Ingen olistad del flyttas. Ingående korrigeringar beräknas från originalposen,
inte från mellanlägen. Om någon del inte kan valideras blir `valid: false`,
`applied: false` och `diagnostic` anger instans-ID, om den är vald och orsaken
(`collision`, `collision_unknown` eller `no_free_contact`). Modellen är oförändrad.

`dry_run: true` kontrollerar utan att ändra modellen eller kandidaterna. Om
resultatet är giltigt kan samma begäran skickas med `dry_run: false` vid samma
revision. En lyckad ändring ger `valid: true`, `applied: true`, en ny revision
och nya poser samt verifierade kontakter för de flyttade delarna. Oförändrade
poser ger ingen ny revision. Äldre kandidater blir ogiltiga efter tillämpning.
Kontrollera sedan resultatet med `preview_model`.

`undo` återställer hela den senaste tillämpade korrigeringen i en ny revision,
inklusive de tidigare kontakterna, förutsatt att ingen annan modellmutation skett
sedan dess. En återställningspunkt lagras i befintlig JSONB-snapshot och följer
inte med vid modellkopiering. Efter återställning eller annan mutation fungerar
`undo` som tidigare (tar bort den senast monterade delen). Ingen fullständig
ändringshistorik eller gemensam rotationspunkt för en delgrupp införs här.

#### Byt bit eller färg utan demontering

Använd `replace_parts(model_id, expected_revision, changes, dry_run=false)`.
Välj upp till 16 distinkta instans-ID:n. Ange `part_id`, `color` eller båda;
utelämnade värden behålls. Ingen referensram krävs.

```json
{"changes":[
  {"instance_id":"middle_plate","part_id":"3710"},
  {"instance_id":"top_plate","color":4}
],"dry_run":true}
```

Hela bytet är atomärt. Instans-ID, exakt LDraw-pose och byggordning bevaras;
motorn flyttar inte andra delar. Färgbyte påverkar inte geometrin. Vid byte
av deltyp återanvänds transformationsvalidatorn, som även kontrollerar
alla efterföljande delar. Motorn kontrollerar tillåtna delar, färger och
slutligt lagersaldo; två delar kan byta typ även om det inte finns extra
exemplar i lager. `insufficient_inventory` anger erforderligt och tillgängligt
totalantal. En ogiltig begäran lämnar revision och kandidater orörda.
Giltig tillämpning skapar en revision, rensar gamla kandidater och kan
återställas med `undo` (`undone: "replacement"`). Ett oförändrat byte skapar
ingen revision. Kontrollera med `dry_run` och `preview_model`.
Byte till en del med annan monteringspose behöver en separat åtgärd;
verktyget söker inte en ny position och intygar inte fysisk demonteringsväg.

#### Kopplingsmedveten korrigering (snap)

Exakta korrigeringar är oförändrade som standard. Vid rotation av en redan
monterad del rekommenderas `snap` för automatisk anpassning till kopplingshöjden:

```json
{"changes":[{"instance_id":"slope","rotate_y_deg":180,
             "snap":{"axes":["up"],"max_distance_ldu":20}}],"dry_run":true}
```

Motorn behåller begärd orientering och utgår från den exakt begärda posen
(inklusive eventuell pivot och explicit förskjutning). Snap kan förskjuta
pivoten men ändrar aldrig orienteringen. Enbart angivna ramaxlar får
justeras: `up` är standard, `right` och `forward` måste tillåtas uttryckligen.
Maximalt euklidiskt korrigeringsavstånd är normalt 20 LDU, högst 80 LDU.
Befintlig kopplingsbaserad placeringsgenerering används i byggordning; redan
monterade delar förbrukar inget lager och deras tidigare poser blockerar inte
sökningen. Alla slutposer kontrolleras med samma validator, även olistade delar.
Ingen olistad del följer med automatiskt. Ingen delkategori eller visst antal
använda undersidesfästen krävs utöver befintliga mekaniska regler.

Minsta sammanlagda kvadrerade korrigeringsavstånd prioriteras, därefter flest
bibehållna kontaktinstanser och flest verifierade kontaktinstanser. Vid exakt
giltig pose behövs ingen sökning. `snap.adjustments` redovisar korrigering
relativt begärd pose; `resolved_changes` är ett direkt återanvändbart exakt
anrop vid samma revision, med samma rotationsaxel och pivot samt
förskjutning från det roterade läget (tom lista betyder ingen mutation). En misslyckad
strikt rotation utan explicit förskjutning söker även horisontellt, på alla
tre ramaxlar inom 20 LDU från den begärda posen. `suggestion_search`
redovisar om sökningen slutfördes. `suggested_transform` innehåller
verifierade exakta ändringar inklusive använd pivot, men tillämpas aldrig
automatiskt. Jämför `suggested_alternatives` med `preview_transforms`.
Vill du tillåta automatisk justering, ange
`snap: {"axes":["right","up","forward"]}`. Delar med asymmetriska utskott
kan behöva en sådan korrigering eller en explicit kopplingsbaserad pivot.
Delmodeller använder motsvarande centrum och snap för hela gruppen; se [delmodeller](docs/submodels.md).
Likvärdiga alternativ ger `ambiguous_snap` vid explicit snap och högst fyra
verifierade alternativ med `resolved_changes`. Vid strikt rotation behålls
ursprunglig diagnostik och motsvarande förslag ges i `suggested_alternatives`. Välj en uttryckligen, eller precisera avsikten. Sökningen är begränsad
till 256 kandidatgrenar; vid `snap_search_limit` är `snap.complete=false`
och ingen ändring tillämpas. Sökningen är avgränsad till motorns stödda
kopplingsfamiljer och ursprunglig byggordning; den bevisar ingen fysisk
monteringsväg.


## Kör lokalt

Använd Python 3.12, FormBlocks vid revision `792ae9e274b6dd62220626e7ab301c2a181bffb2` och ett uppackat officiellt LDraw-bibliotek. CI använder LDraw 2026-11 och kontrollerar arkivens SHA-256 före användning. Arbetsmiljön behöver bara FormBlocks Python-backend från den låsta revisionen och beroendena i `requirements.txt`.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export PYTHONPATH=/path/to/formblocks/backend
export LDRAW_ROOT=/path/to/ldraw
.venv/bin/python -m lego_engine.mcp_server --ldraw "$LDRAW_ROOT"
```

MCP-klienten startar samma kommando och ansluter via standard in/ut. Skapa en modell med `create_model`, hitta delar med `list_parts` och lägg första delen med `seed_part`. Anropa sedan `find_placements` och skicka tillbaka det valda ID:t till `add_part`. Sökning, ändringar och export använder den aktuella revisionen. Vid en ändring ogiltigförklaras tidigare placerings-ID:n. `inspect_model` visar instanser och kontrollutfall. Använd `undo` för den senaste korrigeringen eller placeringen och `export_model` för MPD-innehåll, SHA-256 och dellista. Fältet `complete` gäller bara pilotens avgränsade sökutrymme för de stödda kopplingsfamiljerna och kan vara falskt när budgeten eller svarsgränsen nås.

En verifierad placering har stud- eller axelkontakt inom modellens kontrollprofil och passerar FormBlocks överlappskontroll för slutpositionen. Monteringsvägen och fysisk provbyggnation redovisas som okända respektive oprövade.

## Verifiera exempelmodellerna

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

## Privat MCP-pilot över HTTPS

HTTP-läget använder samma konstruktionsverktyg över Streamable HTTP. OAuth upptäcks via MCP-serverns metadata. Google autentiserar användaren, tjänsten kontrollerar verifierad e-post mot allowlistan och modeller kopplas till Googles stabila konto-ID. Åtkomstpolicy gäller för varje verktygsanrop.

Konfigurera en Google OAuth-klient av typen **Web application**. Lägg till den fullständiga adressen för tjänstens Google-callback, exempelvis `https://lego.example.org/oauth/google/callback`. ChatGPT:s egen callback har ett annat syfte och hämtas från MCP-anslutningens inställningar.

| Miljövariabel | Värde |
| --- | --- |
| `MCP_PUBLIC_ORIGIN` | Tjänstens externa HTTPS-origin, exempelvis `https://lego.example.org`. |
| `GOOGLE_CLIENT_ID` | Klient-ID:t från Google Cloud. |
| `GOOGLE_CLIENT_SECRET` | Hemligheten från Google Cloud. Sätt den i driftmiljöns hemlighetshantering. |
| `GOOGLE_ALLOWED_EMAILS` | Kommaseparerade Google-konton, som `person@example.org`. |
| `MCP_OAUTH_REDIRECT_URIS` | Sätt `https://chatgpt.com` för ChatGPTs dokumenterade OAuth-callbacks utan att känna till anslutningens callback-ID. Alternativt anger du exakta, kommaseparerade HTTPS-callbackadresser. |

Starta en instans bakom en HTTPS-proxy som bevarar den externa Host-headern. Servern lyssnar på loopback som standard. Använd `--host 0.0.0.0` endast om proxyn når servern via ett internt nät eller en container. Begränsa anropsfrekvensen för de publika OAuth-endpointsen i proxyn och håll OAuth-frågesträngar utanför åtkomstloggarna.

```bash
.venv/bin/python -m lego_engine.mcp_server --transport http --ldraw "$LDRAW_ROOT" \
  --cache /path/to/private/persistent/cache
```

Lägg till `https://lego.example.org/mcp` i MCP-klienten och använd dynamisk klientregistrering. Med PostgreSQL-konfiguration sparas registrerade klienter, access- och refresh-sessioner och modeller i databasen. Access- och refresh-token lagras endast som SHA-256-hashar. Klientmetadata inklusive eventuella klienthemligheter behöver kunna läsas av MCP SDK för klientautentisering, så skydda databasen och dess säkerhetskopior. Giltiga sessioner överlever omstart med samma tjänsteorigin och allowlista; access-token gäller högst en timme och refresh-sessionen högst sju dagar från inloggningen. Uppdatering av token är atomär och återkallelse beständig. Pågående Google-inloggningar och kortlivade engångskoder måste däremot göras om vid ett avbrott. Utan PostgreSQL används som tidigare SQLite för klientregistreringar och processminne för sessioner och modeller.

Det automatiska testet använder tjänstens faktiska OAuth- och MCP-endpoints samt en lokal nyckel som simulerar Googles ID-token. I en driftsatt miljö ska två tillåtna Google-konton kunna bygga och exportera egna modeller. En användare utanför allowlistan ska nekas inloggning och ett annat tillåtet konto ska nekas åtkomst till den första användarens modell.


## Privat webbportal

Öppna tjänstens HTTPS-adress, exempelvis `https://lego.example.org/`. Logga in med samma Google-konto och allowlista som för MCP. Portalen återanvänder den befintliga Google-callbacken; ingen ny callback behöver konfigureras. Under **Mina modeller** visas dina modell-ID:n, antal monterade delar och aktuella revisioner med paginering. MCP och portalen läser samma ägarisolerade modellager. Ge modellen ett valfritt namn vid `create_model(name="Min bil")` eller ändra namnet i portalen. Namn visas även av `list_models` när de är satta. Klicka på en modell för detaljer, dellista och inventory. Modellerna har ännu inga miniatyrbilder.

Webbinloggningen har en separat, säker HttpOnly-cookie; den kan inte användas som MCP-bearer-token. Med PostgreSQL lagras webbsessionen som en hash, med högst sju dagars giltighet, och överlever omdeployment. Allowlistan kontrolleras även för befintliga webbsessioner. Utloggning återkallar webbsessionen men ändrar inte MCP-inloggningen. Pågående Google-inloggningar behöver startas om om processen avbryts. Utan PostgreSQL är webbsessioner tillfälliga.

På detaljsidan kan du spara namn, duplicera modellen, ladda ned aktuell MPD och radera modellen permanent efter en separat bekräftelse. Duplicering skapar nya modell- och instans-ID:n och en oberoende kopia av inventory och delplaceringar, med revision 0. Namnbyte skapar en ny revision och ogiltigförklarar äldre placeringsförslag. Ändringar använder aktuell revision och CSRF-skydd; radering och duplicering är ägarisolade och tillgängliga via webben, inte via nya MCP-verktyg. En tom modell saknar MPD tills den har en monterad del. Namn lagras i befintliga modellsnapshots utan ny databasmigration.

Detaljsidan för en byggd modell har en interaktiv 3D-förhandsvisning med verklig LDraw-geometri från FormBlocks. Dra för att rotera, använd scroll, nypgest eller knappar för att zooma och återställ vyn vid behov. Piltangenter, +/− och Home fungerar också. Geometrin hämtas från samma tjänst, ägarisolerad och låst till aktuell revision. WebGL krävs; visningen använder opaka material och har en gräns på 500 000 trianglar. MPD och modellhantering fungerar även när förhandsvisningen saknas. Ingen renderingsserver, extern JavaScript-tjänst eller ny databas krävs. Modellöversikten visar automatiska miniatyrbilder (320 × 200 PNG) av samma geometri i en fast 3D-vy. Bilder hämtas först när de behövs, är ägarisolerade och låsta till modellrevisionen. De genereras lokalt på servern och återanvänds i en begränsad minnescache (128 bilder); efter omstart byggs de upp igen vid behov utan databasändring. Tomma modeller har en platshållare; mycket komplex geometri kan sakna miniatyrbild utan att modellhanteringen påverkas.

## Persistent lagring (PostgreSQL)

Använd samma PostgreSQL-instans som Blender Workspace, men en **egen databas och roll**. Skapa databasen och rollen med ordinarie DBA-rutin; motorn skapar enbart sina egna tabeller i den redan skapade databasen. Sätt följande variabler i driftmiljön:

| Variabel | Exempel |
| --- | --- |
| `PGHOST` | Privat adress till PostgreSQL |
| `PGPORT` | `5432` (standard) |
| `PGUSER` | `lego_construction_engine_app` |
| `PGPASSWORD` | Rollens lösenord (hemlighet i Coolify) |
| `PGDATABASE` | `lego_construction_engine` |
| `PGSSLMODE` | Valfritt; enligt serverns TLS-konfiguration, t.ex. `verify-full` |

Coolify kräver `PGHOST`, `PGUSER`, `PGPASSWORD` och `PGDATABASE`. En separat engångstjänst `migrate` kör transaktionella, versionsregistrerade migreringar under PostgreSQL-lås innan `engine` får starta. Även motorn verifierar databaskonfigurationen vid start och kör migrationerna idempotent. Om databasen inte går att nå eller migrationen misslyckas startar inte MCP-servern. Utanför produktions-Compose kan alla PG-inställningar utelämnas för lokal testning i minnet; ofullständig konfiguration avvisas. PostgreSQL exponeras inte via Compose och lösenordet anges separat, inte i en URL. Behåll volymen för LDraw och cache. Vid första start med PostgreSQL importeras befintliga klientregistreringar från SQLite om filen finns (utan att skriva över tidigare importerade klienter). Befintliga processlokala sessioner kan inte flyttas automatiskt; första övergången kräver normalt ny inloggning.

Varje godkänd revision sparar hela modellens aktuella tillstånd (del-ID, instanser, färger, poser, kopplingar, ordning, inventory och delurval). Ändringar använder en atomär revisionskontroll i databasen. `list_models` visar egna modell-ID:n, revisioner och delantal med paginering. Motorn återställer sitt rumsindex från den sparade modellen vid behov; temporära placeringsförslag sparas inte och måste sökas om efter omstart. Inga gamla modeller i processminnet migreras automatiskt.

## Driftsätt en release i Coolify

Publicera en GitHub Release med exempelvis taggen `v0.1.0`. GitHub Actions bygger och testar Linux-imagen för amd64 och publicerar den som `ghcr.io/erland/mcp-lego-construction-engine:v0.1.0`. En förhandsrelease som `v0.1.0-rc.1` får sin egen tagg.

### Förbered den gemensamma PostgreSQL-instansen

Skapa en egen databas och roll på den PostgreSQL-instans som redan används av exempelvis Blender Workspace. Exempel i en administrativ `psql`-session:

```sql
CREATE ROLE lego_construction_engine_app LOGIN;
\password lego_construction_engine_app
CREATE DATABASE lego_construction_engine OWNER lego_construction_engine_app;
```

`\password` är ett psql-kommando som frågar efter lösenord interaktivt. Tillåt anslutning från Coolify-containrarna via privat nät och serverns autentiseringsregler. Använd aldrig Blender Workspaces databas eller roll för LEGO Construction Engine. Om PostgreSQL redan körs i Coolify behöver dess interna adress/nät vara åtkomlig från båda tjänsterna; använd samma värd och port som i Blender Workspace om det nätet är tillgängligt. Databasen ska inte exponeras publikt enbart för detta.

### Uppdatera eller skapa Coolify-applikationen

1. Använd en Docker Compose-applikation från repot med `/compose.yaml`. För en befintlig installation, behåll samma resurs och volym.
2. Sätt **`ENGINE_IMAGE`** till den nya versionsmärkta GHCR-imagen; samma image används för båda tjänsterna. Fyll i PG-inställningarna i tabellen ovan, behåll Google- och MCP-inställningarna. Lägg lösenord och klienthemlighet som maskerade miljövariabler i Coolify. `PGPORT` har standardvärdet 5432, `PGSSLMODE` standardvärdet prefer. Använd tjänstens korrekta TLS-konfiguration, t.ex. verify-full med betrodd CA där det stöds.
3. Koppla HTTPS-domänen **endast** till tjänsten **`engine`** på intern port **8000**. `migrate` har ingen domän, och ska avslutas med kod 0. Compose innehåller ingen PostgreSQL-container.
4. Driftsätt. Kontrollera att `migrate` loggar `Verified migrations: 1, 2, 3` och att `engine` startar. Om migrationen misslyckas, korrigera databasinställningar eller nätåtkomst innan ny deployment.
5. Vid övergång från processlokal OAuth krävs normalt ny inloggning en gång. Skapa en testmodell, kontrollera `list_models`, gör en omdeployment och kontrollera att modellen går att exportera med samma giltiga session.

Compose behåller den namngivna volymen `engine-data`. Vid första starten hämtar tjänsten det officiella LDraw-arkivet, verifierar SHA-256 för version 2026-11 och packar upp det i volymen. Efter det används de sparade filerna. Modeller och OAuth-sessioner ligger i PostgreSQL, inte i volymen. Säkerhetskopiera databasen före uppdatering och bevara samma databas, roll, tjänsteorigin och volym. Befintliga klientregistreringar importeras om den gamla SQLite-filen finns kvar; tidigare modeller som bara finns i minnet kan inte återställas av databasen. Kontrollera databasschemats kompatibilitet innan återgång till en äldre image; äldre versioner kan avvisa nyare migrationer.

CI kör ett lokalt PostgreSQL-test som separat container utanför produktions-Compose, verifierar obligatoriska databasuppgifter, blockerad start vid felaktig migration, samt samma OAuth-session och MPD efter omdeployment. Release-workflowet använder samma kontroll innan image publiceras.

Första starten behöver nå LDraws nedladdningsserver. Om servern byter ut det förväntade arkivet stoppas installationen vid hashkontrollen. Om du redan har det verifierade arkivet kan du förse containern med det som en skrivskyddad fil och sätta `LEGO_LDRAW_ARCHIVE` till sökvägen inne i containern. Docker Image-läget stöder även ett redan uppackat bibliotek monterat skrivskyddat på `/ldraw`.
