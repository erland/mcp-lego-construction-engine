# Delstöd och kopplingsmekanik

Katalogen använder LDraws metadata och identifierade kopplingsgränssnitt från FormBlocks. Upprätta studs stöds för `Baseplate`, `Brick`, `Plate`, `Slope`, `Tile` och fordonsdelar i `Car`, `Panel`, `Wedge` och `Windscreen` när FormBlocks hittar gränssnitten. Ett chassi kan vara ankare via toppstuds. Delar i kategorin `Vehicle` tas in i katalogen när motorn hittar en hjulpinne eller ett studgränssnitt som den känner igen. Det omfattar även främre hjulhus, karossdelar och fordonsbaser utan hjulpinne. MCP-provet monterar bland annat 98835 (från 60283), 93587, 93597, 80567 och 93591 samt kontrollerar att ett möjligt monteringsläge för 98835 avvisas när däcket tar plats. Fordonsbasen 510 kan vara ankare via toppstuds. Identifiering av studfästen innebär inte stöd för en eventuell separat hjulupphängning eller rörlig mekanik. Provet monterar två fälgar och däck på `24055`. För en del som ska monteras ovanpå chassit behöver motorn hitta ett underfäste. Kategorierna `Technic` och `Wheel` omfattar även raka axlar och kompatibla hål. Det gäller till exempel hjul med kryssaxelhål, även kompletta hjul med däck som är definierade som en del i LDraw. Technic-kategorin omfattar också släta pinnar och friktionspinnar med geometri för runda pinnhål. Kategorierna `Bar` och `Antenna` samt delar med clips eller handtag i de andra stödda kategorierna kan monteras via clips och stänger.

Kategorierna `Door` och `Window` använder samma identifierade kopplingsgränssnitt som övriga katalogen. Det omfattar bland annat vänster- och högerbildörrar (3821/3822, 92262/92263) samt fönster- och dörramar i flera storlekar. Placeringarna är styva: dörrarnas rörelse och infästning av öppningsbara fönsterglas som 86210 är ännu inte verifierade.

Kategorin `Bracket` omfattar vinklade och förskjutna fästplattor med identifierade kopplingar. För nedåtriktade flänsar kan fästets undersida ligga högre än delens nedersta punkt. Motorn hittar då monteringsplanet från LDraws öppna kaviteter och kontrollerar åtkomsten i hela meshgeometrin. Eventuell felaktig voxelfyllnad i den verifierat öppna kaviteten tas bort vid kollisionskontrollen; flänsen får fortfarande inte tränga in i andra delar. MCP-provet monterar bland annat `73562`, `5712`, `36840`, `73825`, `99207`, `99781`, `44728` och `2436a` och fäster vanliga plattor eller tiles på dem. Även om delens nedre fästen redan är identifierade kan motorn återvinna saknade fästen under ett upphöjt plattplan. En faktisk uppåtriktad stud ger en kandidat en platthöjd (8 LDU) nedanför sitt plan; hela den utplattade LDraw-meshen måste visa verklig anläggningsyta, fritt inträde, tak och omslutande grepp. Inga delnummerprofiler krävs. I den låsta LDraw-versionen tillför detta 33 fästen på tio konsoltyper, bland annat `73562`, `18671`, `5712`, `11215` och `4732`. Befintliga fästen bevaras och vanlig placerings-, kollisions- och kontaktvalidering gäller fortsatt.

Kategorierna `Wing` och `Arch` använder samma studmekanik. Kilplattor med en explicit öppen monteringskavitet kan kompletteras med studpositioner som FormBlocks undersidesprov bekräftar, även om den redan hittat ett centrumfäste. MCP-provet monterar `51739` på en 2 x 2-platta, samt vänster- och högervarianterna `41769` och `41770` (även deras aktuella LDraw-ID:n `41769a` och `41770a`) via identifierade ändfästen. Bågarna `3659`, `92950` och `3307` monteras över två separata pelare och binder ihop dem; ett hinder i bågens öppning avvisas vid kollision. Alla möjliga monteringslägen och fästen hos varje delvariant är inte verifierade.

Kategorierna `Container`, `Tap` och `Minifig Accessory` använder befintliga stud- och clip/bar-kopplingar när FormBlocks känner igen dem. MCP-provet monterar låda 30150, kran 4599b och surfbräda 90397 med studs, samt 64644, 92585, 76700 och 4349 i en clip. Accessoarer vars LDraw-beskrivning anger exempelvis snöre, rep, nät, flexibel piska eller hel kedja undantas; motorn simulerar inte flexibla delar eller rörlighet. Delar utan igenkänd koppling stöds inte enbart genom sin kategori.

För `Tile` och `Slope` utan igenkänt underfäste finns ett kompletterande geometriprov på studrutnätet. För slopes med redan identifierade underfästen kompletteras även geometriskt verifierade försänkta monteringsplan. Rundade tiles kan ha avbrutna väggar runt fästet och slopes kan ha ett försänkt monteringsplan. Provet kräver fri åtkomst för studen, tak, anliggningsyta och omslutande närliggande väggkontakter från LDraws fullständiga mesh. Det gäller även mönstrade och spegelvända referenser. MCP-provet monterar bland annat kvartscirkeln `25269`, dess mönstrade variant `25269p01`, halvrunda `1748` samt `29119` och `29120` på studfästen. Regressionstestet för `11477` och `15068` verifierar kopplingar på två höjdnivåer och placeringar där bara ett underfäste används. Ett stud under en geometriskt verifierad försänkning kan undantas från den rektangulära footprint-blockeringen endast när den exakta placeringens solidkollisionskontroll redan godkänts. Överhäng som kolliderar med en stödplatta avvisas av den oförändrade kollisionskontrollen. När avsmalnande undersideskonturer inte ger ett giltigt rutnät används delens identifierade toppstuds som kandidatpositioner för underfästen. Samma geometriska prov krävs för varje kandidat; toppstuds i sig är inte belägg för ett underfäste. Regressionen verifierar fyra underfästen i mittsektionen av `52501` (lokal Y=24 LDU) och fyra underfästen på `5119`, samt avvisar falska lägen och verkliga kollisioner. Fysisk passform och alla tänkbara monteringslägen är inte verifierade.

Delvis identifierade rundade plattor och tiles kan också sakna underfästen även när FormBlocks redan hittat centrum- eller tubfästen. För `Plate` provas saknade säten en standardplatthöjd under verkliga toppstuds vid lägsta monteringsplanet. För runda, rundade eller kurvade `Tile` provas saknade standardrutnätspositioner även med befintliga fästen. Samma krav på fri insticksvolym, tak, anläggningsyta och omslutande grepp gäller; native-fästen och kollisionskontrollen bevaras. Bland annat kan tre `18980` staplas med tio studkontakter per skarv; kompletterade säten provas även på `30357`, `30565`, `6003`, `22888`, `5520`, `67095` och `7212`. Tiles utan toppstuds får inga påhittade toppfästen.

För `Brick` vid standardhöjd (24 LDU) kan samma toppstudsrutnät belägga saknade fästen i djupare kaviteter. Fritt instick, tak, anläggningsyta och omslutande grepp på tre höjder krävs; små avrundningsfel i befintliga grid-fästen korrigeras enbart mot identifierade toppstuds. Klossar med nederkant som är öppen i diagonalerna, till exempel `92947`, saknar vägg i de fasta riktningarna och anläggningsyta under provpunkterna. Där godtas fästet om de exakta väggkontakterna (även kanter mot mittröret) omsluter stud-positionen på alla tre höjder utan att inkräkta på den. Motorn skiljer på grepp och passiv tangentkontakt i de diagonala mellanrummen hos rundade klossar. En sådan passiv position kan endast frigöra ett annars felaktigt footprint-avslag efter godkänd solidkontroll, utan att räknas som kontakt eller frikoppla en upptagen socket. Stapling i båda byggordningarna provas på tio klosstyper, bland annat `3063b`, `2577`, `5152`, `47974`, `3941`, `6143`, `6222` och `18897`.

Intill ett rör på undersidan (`stud4*` i LDraw) godtas de fyra diagonala lägena som fästen, oavsett kategori och höjd, till exempel de övre fästena under knopparna på stänkskärmen `98835`. Meshen måste visa att en hel knopp går in, har tak och anliggning och hålls runt om på tre höjder; endast här räknas väggar upp till 0,75 LDU från knoppen (annars 0,5). Minifigurdelar och hopsatta delar med egna profiler undantas. Kollisionskontrollen gäller som vanligt, så ett fäste kan fortfarande nekas för en viss del. På samma sätt griper en massiv stång (`stud3*`) knoppen på var sida om sig, till exempel under knopparna och i de främre hörnen på `52031`. Där räcker tre kontakter (stången, motstående vägg och en sida), som i en ett studs bred kloss, med den vanliga toleransen 0,5 LDU.

Upprätta studkopplingar kan verifieras och sökas oavsett byggordning: en ny del kan monteras ovanpå eller under en befintlig del. Vanliga placeringsförslag prioriteras före rena undersidesinsättningar om inget mer specifikt läge efterfrågas. `anchor_top_region` kräver fortfarande en kontakt på ankarets toppstuds, och `side_studs_only` kräver sidokontakt. Alla 15 underfästen på `18980` (tio ordinarie och fem offset-rörfästen) bevaras; regressionen monterar 1×3, 1×4 och 1×5-plattor på centrumraden i båda ordningarna, inklusive halvstudsförskjutning. Faktisk monteringsväg och fysisk passform är inte verifierade.

En rektangulär footprint från FormBlocks kan också blockera en fri stud vid en oregelbunden del, trots att den verkliga geometrin lämnar plats. Motorn förfinar då enbart studblockeringen vid den exakta, redan kollisionskontrollerade slutposen: studens cylindriska infästningsvolym måste vara fri från inträngande voxlar i den andra delens kända solidgeometri. Tangentiell kontakt med en vägg eller anliggningsyta är tillåten; kontrollen använder hela voxelcellen, inte dess samplingspunkt, och behåller den ordinarie kollisionskontrollen. En omatchad kompatibel socket, okänd eller för grov solidgeometri och övriga blockerade kopplingar släpps inte igenom. Regeln gäller oavsett delkategori och byggordning; minst en verklig ledig koppling krävs fortfarande. Regressionstestet för steg 12 i 60312 placerar `3710` med två av fyra underfästen på `3020` mellan två hjulhus `98282` och provar även omvänd monteringsordning, kollision och upptagna kopplingar. För steg 35 provas motsvarande vindruta `57783` på två separata sidoplattor, med två oanvända underfästen och studs som ligger tangentiellt mot innerväggen. Båda byggordningarna samt intrång och tangentkontakt på voxelcellnivå verifieras.

Om cylinderprovet avvisar en stud vid en facetterad innervägg kan motorn dessutom prova den verkliga LDraw-primitiven `stud.dat` eller `stud2.dat` i dess ursprungliga orientering. Den kräver fullständig mesh, ett normalt undersidesplan och fri åtkomst från undersidan, och testar varje närliggande triangel mot studens öppna 16-sidiga volym. Endast 0,002 LDU källavrundning tillåts. Detta löser bland annat `18973` (även `18973p01`), `18972`, `65632`, `65633`, `76796` och `41883` utan delnummerundantag. De sex första provas i båda byggordningarna; `41883` har en separat begränsning i omvänd snappning. Ingen ny socket skapas och den befintliga solidvalideringen, upptagna fästen och krav på verkliga kontakter gäller fortfarande. Fysisk passform och monteringsväg är inte verifierade.

Kontaktvalideringen kräver exakt passning, så avrundning från delens kontur justeras i alla kategorier: konturhärledda grid-fästen flyttas till delens egen toppstudskolumn inom 0,5 LDU, och övriga fästen högst 0,05 LDU från halv-LDU-rutnätet rundas till det; större avvikelser lämnas orörda. I försänkta plan godtas anliggning även mot fyra rörändar diagonalt runt cellen. De samplade geometriproverna för studfästen finns gemensamt i `lego_engine/stud_geometry.py`: fri insticksväg, öppet monteringsplan, takdjup, anliggningsytor och radiella kontakter. Plates/tiles/slopes, bricks, huvudbonader och konsoler väljer fortfarande sina egna provpunkter och greppkrav. Passiv tangentkontakt räknas inte som ett fäste. Voxel- och exakt facetterad meshfrigång förblir separata valideringar; ingen förändring av toleranser eller MCP-kontraktet.

För `Bar`-delar med clips där FormBlocks saknar en koppling kompletteras den från meshgeometrin. Inlinade gripklor identifieras genom en 8 LDU bred öppen cylindrisk gripyta med omslutande kontakter vid flera tvärsnitt. Genombrutna skaft med en partiell cylinderprototyp accepteras bara på sammanhängande avsnitt med intakt omkrets och fri bar-yta enligt FormBlocks. MCP-provet monterar `48729a`, `48729b`, `3484` och det flyttade ID:t `48729` i vanliga clips och sätter en bar i respektive gripklo. Samma identifiering hittar clips i `30095` och `6020`. Fel axeltyp och upptagna gripytor avvisas. Fysisk snäppning och rörelsebanor testas inte.

Hjul med den gemensamma LDraw-fälgkroppen `s/93593s01.dat` (6.4 × 11) använder befintlig `wheel_pin_bore`: även 93593, 93594, 93595, mönstrade varianter och 30838 kan monteras utan del-ID-undantag. 21445 (1×2 plate med hjulpinne), 4600, 4488, 24055 och 39767 har redan verifierade hjulpinnar. Den exakta förstärkta varianten 66897 saknas i det pinnade LDraw-biblioteket. 21445 är ett närbesläktat alternativ, inte en automatisk alias eller exakt ersättning. Den nya fälgprofilen verifierar hjulmontering, inte däckpassning för denna fälgfamilj.

För offsetfälgar kan tvådelade officiella LDraw-hjul/däck-shortcuts och
matchande cylindriska band belägga däckets monteringsplan utanför fälgens origo.
Befintlig däckprofil och kollisionskontroll används. 6014b med 87697 eller
6015 och äldre kompatibla hjulhållare är verifierade; 6014a har samma däckprofil
men inget verifierat hjulpinnshål. Vid setanalys kan den direkt namngivna
skårade fälgvarianten korrigera ett äldre flyttat design-ID som mekanisk
referens, inte som exakt inventarie-ID. Se [hjulvarianter](coverage-wheel-identity.md).

`bar_socket` kompletterar FormBlocks för `Bar`, `Minifig Accessory` och `Antenna`: inverterade slutna cylinderreferenser måste ha 3.2 mm diameter, fri öppning, cylindrisk insida i flera tvärsnitt och en verifierad botten. En stång måste sitta helt i hylsan vid sitt ena ändläge; upptagna lägen och kollisioner avvisas via samma slutposekontroll. Paddelhuvud 31990, stånghylsor 11090, 23443 och 84868 omfattas av samma geometriregel. Det är inte en generell regel för alla hål. Ihåliga studs (`stud2.dat`, `stud2a.dat`) vars borrning är fri rakt igenom delen, som på `3062b` och `4733`, får dessutom en `bar_socket` där en stång kan passera på valfritt djup; delen kan alltså träs på stången. En ihålig stud vars borrning har botten eller vägg bakom sig omfattas inte. Fysisk passform är oprövad.


FormBlocks identifierade sidostuds kan ta emot kompatibla studfästen längs modellens X- och Z-axlar. `list_parts` visar `side_stud` för delar med sidostuds i sin LDraw-orientering, till exempel `30414` och `87609`. Ange `side_studs_only: true` i `find_placements` för att söka enbart sidoplaceringar. Med `anchor_id` måste sidokontakten sitta på just den angivna delen. En sådan placering redovisas med både `stud_contact` och `side_stud_contact`. FormBlocks kontrollerar kollision och om fästet är ledigt även när en vanlig kloss eller platta har vridits på sidan.

City-fälgar med identifierad hjulpinnsborrning kan monteras på hjulpinnar som LDraw beskriver med `wpin`-primitiver. Däck med identifierad centrumkanal listas under `Tyre` och monteras på fälgar med matchande bredd och anliggningsyta. Det är verifierat för fälg `11208` och däck `11209` på chassi `65202` från 60312, samt fälgen på hjulplatta `4600`. Varje fälg och däck läggs till som en egen del. Hjulpinnarnas fälgstöd omfattar även `4624` och fälgar med LDraw-primitiven `wpinhol2.dat`, inklusive `30027b`–`30027d` och `6014b`. MCP-provet kontrollerar att alla fem kan monteras på hjulplatta `4600`. Motorn kan läsa däckprofiler med koniska övergångar och fälgar byggda av cirkelsektorer. MCP-provet verifierar däck `3641` och `4084` på fälg `4624` samt `30028b` på `30027b`. Det avvisar däck med fel diameter eller bredd. Ihåliga hjulpinnar med LDraw-primitiven `wpin5a.dat` kan kombineras med en anslutande `wpin5e.dat` för att få fästets fulla längd. MCP-provet hittar monteringslägen för `4624`, `30027b` och `11208` på hjulhållarna `39767` och `7222`. Hjulhus med en uttryckligt modellerad, öppen fästkavitet i LDraw kan monteras på studs vid kavitetens höjd. Provet för 60312 monterar fyra hjulhus `50745` över hjulen på chassi `65202` och kontrollerar att ett förskjutet hjulhus avvisas vid kollision med däcket. Det lägre hjulhuset `28326` använder samma geometritolkning.

Motorn skiljer även förstärkta, breda hjulpinnar (LDraw-subdelen `40687s02.dat`) från de mindre City-pinnarna. Ett nav med motsvarande försänkta borrning identifieras från cylinderytorna. Fälgens däckanliggning kan vara uppdelad av en öppen försänkning. MCP-provet monterar två fälgar `55981` och däck `58090` på hjulhållaren `40687` (hjulkedjan i 60453). Samma däckprofil finns i `30391`, `30648`, `35578`, `56891`, `89201` och `92402`, som också provas i placeringssökningen. Fel pinnfamilj och fel däckprofil avvisas. Den breda hjulpinnen härleds endast när den igenkända subdelen används; andra förstärkta pinnar behöver fortfarande belagda gränssnitt.

`list_parts` filtrerar på LDraw-kategori (`category`), del-ID eller beskrivning (`query`). Svaren visar delens kategori och möjliga kopplingsgränssnitt. Använd `limit` och `offset` för fler träffar. Ett utelämnat delurval betyder alla stödda delar. En angiven lista med del-ID:n begränsar sökning och placering, även när listan är tom. Kända flyttade LDraw-ID:n som `3023` fungerar fortfarande när de anges uttryckligen. LDraw-alias som `99563` tolkas genom sin källreferens. Om ett vanligt ID inte finns i LDraw söker motorn en entydig, exakt `BrickLink`-nyckel i LDraws metadata. Ange `bricklink:ID` eller `rebrickable:ID` för att uttryckligen välja källa, exempelvis `bricklink:3660`. Om flera källposter använder samma ID avvisas det i stället för att gissa variant. Befintliga LDraw-ID:n har företräde vid okvalificerad sökning, även när de inte stöds. `list_parts` och `inspect_model` visar både begärt `part_id` och `ldraw_id`; MPD och dellista använder LDraw-ID:t. En tillåtelselista gäller exakt de begärda ID:n (den öppnar inte automatiskt andra alias till samma del). Kopplingsgränssnitt och kollisionskontroll krävs fortfarande. Dekorerade bitar ersätts inte automatiskt med odekorerade.

**Geometrisk katalogsökning:** Kombinera `category`, `query`, `required_connections` (alla angivna kopplingsgränssnitt måste finnas), `min_size_ldu`, `max_size_ldu` och `minimum_quantity`. Gränserna gäller hela delens XYZ-dimensioner i LDU inklusive utskjutande studs; en studbredd är 20 LDU. X och Z får byta plats som vid ett kvarts varvs rotation kring Y (avaktivera med `allow_horizontal_rotation: false`). `size_ldu` visar alltid dimensionerna i delens lokala LDraw-orientering. Till exempel hittar `{"category":"Plate","max_size_ldu":[40,12,20],"required_connections":["top_stud","underside_stud_socket"],"minimum_quantity":2}` plattor som ryms inom 2 x 1 studs och finns i minst två exemplar. Utan `minimum_quantity` visas även slutsålda delar; obegränsat inventory uppfyller alla antalskrav. Filter kombineras före paginering. Begränsa gärna breda sökningar med kategori eller text först, eftersom geometrin måste analyseras för kandidater. En katalogträff är inte en verifierad placering; använd `find_placements` för det.

Större däck kan ha separata anliggningsytor och en bredare hålighet i mitten. Motorn läser kompletta inåtvända LDraw-ringar och koniska övergångar, samt uttryckliga polygonringar med matchande skuldror för fälgar utan motsvarande primitiver. MCP-provet monterar 56898 på 56904 och 70695 på 56145 respektive 54087, med fälgen monterad på kryssaxel. Fel bredd, diameter och dubbla däck avvisas. Stödet omfattar källbelagda ringprofiler, inte godtyckliga däckformer.

**Kolvmotor och CV-knut.** Kolven 2851 står rättvänd i cylindern 2850a/2850b
var som helst längs sitt slag (`engine_cylinders.py`); sökningen föreslår det
översta läget, andra höjder anges med koordinater. Vevstaken 2852 hängs med sin
kula i kolven. CV-knutens skål 92906 tar drivaxeln 32494 (kula med radie 6).
Vinklade lägen anges med exakt rotation.

**Differentialer.** 62821 och 6573 tar tre koniska drev 6589 (två på de
utgående axlarna och ett på tappen emellan), 17 LDU från mitten med tänderna
inåt (`differentials.py`). Husens kuggkransar räknas som kugghjul, så ett
parallellt drev kan driva båda husen och ett vinkelrätt koniskt drev 62821.

**Drivring.** 18947 glider på axelskarven 18948, vänd åt valfritt håll, från
friläget i mitten upp till 10 LDU åt vardera sidan (`driving_rings.py`), där den
går in i kopplingshjulen 18946, 35185 och 35186. Sökningen föreslår ytterlägena;
övriga lägen anges med koordinater. Äldre drivringar (6539) stöds inte.

**Gångjärn och knopphjul.** Överdelen 6134 vrids på gångjärnsbasen 3937 på
samma sätt som 3938 (`brick_hinges.py`). Knopphjulen 32072 och 5405 räknas som
kugghjul som går i ingrepp med varandra två studs isär.

**Länk mellan två kulor.** När två fria kulor i modellen sitter lika långt
isär som länkens skålar (100 LDU för 2739a och 32005) föreslår sökningen läget
genom båda, i vilken vinkel som helst (`ball_links.py`). Avståndet måste stämma
exakt.

**Officiella hjul/däck-par.** Varje officiell LDraw-sammansättning av en fälg och
ett däck på samma axel går att montera i det läget, även när sätena läses olika
eller inte alls. Paret får då en egen koppling som bara de två delar, och deras
överlapp godtas bara i det officiella läget. Ett mönstrat utförande räknas som
sin grunddel. Andra kombinationer kräver som förut att de lästa sätena passar.

**Kulleder.** En kula passar bara i en skål av samma storlek. Kulor med radie 8
(dragkulor) kommer från FormBlocks. Kulor med radie 12,8 och 19/18 mm-kulorna
läses ur sfärytorna (`ball_joints.py`). Skålar saknar gemensam primitiv och står
därför i en lista per LDraw-fil i samma modul: Technic-länkarna 2739a, 32005,
4514, 5996 och 6610, styrarmarna 5997, 15459, 31794 och 57515, klossarna 57910,
62712, 67696 och 92013, blocket 32172, kulhjulsfästet 39370 samt skålen 92911,
som tar stålkulan 99948 eller den C-formade leden 92910.
Länkarna har inga andra fästen. En länk hängs på en kula och kan vridas; att
spänna den mellan två redan monterade kulor lyckas bara när deras avstånd och
riktning passar en av sökningens orienteringar. Andra skålar, till exempel 53585,
och 1938, stöds inte än.

Går däckets läppar ner i spår i fälgen kan spårbottnen se ut som fälgens säte.
Fälgen får däckets radie när en officiell sammansättning monterar däcket
centrerat och det når ner med exakt de två band som lästes som säte. Det gäller
fälg 49294 med däck 56907 (34 x 56).

LDraw-kategorierna `Support`, `Cylinder`, `Exhaust`, `Plant`, `Cone`, `Dish`, `Fence`, `Plane`, `Rock` och `Tail` använder samma identifierade kopplingsgränssnitt som resten av katalogen. Delarna måste ha minst en igenkänd koppling. Beskrivningar som uttryckligen anger Duplo, Quatro, Primo eller flexibla delar undantas i dessa kategorier. MCP-provet monterar bland annat stöd `3940b`, cylinder `58176`, avgasrör `65571`, samt växtdelarna `2435`, `32607` och `51270`. Cylindern kan monteras i clip `4085d`, medan `15712` avvisas vid kollision. De sex nya kategorierna verifieras med två monteringar vardera i [kategoriprovet](../tests/test_catalog_categories.py). En kategoriaktivering är inte ett löfte om alla kopplingar; delar utan identifierade kopplingar avvisas fortfarande. Se [kategoritäckning](coverage-rigid-categories.md).

En frivillig inventeringskontroll för sex referensset (60312, 60383, 60453, 60283, 60287 och 60369) finns i `tests/fixtures/reference-inventories.json`, med källor och avgränsning. Kör från projektroten med samma PYTHONPATH som testsviten: `python scripts/audit-reference-inventories.py --ldraw /path/to/ldraw`. Den rapporterar källtrogna del-ID:n, identifierade kopplingsgränssnitt och kvarstående poster; det är inte en provbyggnad av seten, och klistermärkesposter ingår där de finns i inventeringsunderlaget.

Standardminifigurer kan byggas av en stel överkropp, höft/ben-sammansättning, huvud, huvudbonad och tillbehör. Motorn skiljer på halsens djupa tapp, det nycklade dubbla höftfästet, studfästen under fötterna och på benens baksida samt handens vinklade clip/bar-grepp. Sammansatta delar behåller sina interna LDraw-transformer; upptagna interna kopplingar exponeras inte. Placeringssvaren visar `minifig_neck_contact` och `minifig_hip_contact`. En komplett upprätt figur och greppade bartillbehör är digitalt verifierade, men individuella axel-, handleds- och benleder samt rörliga figurer stöds inte generellt. Se [minifigurernas mekanik](minifig-body.md).



`add_part` tillämpar ett valt `pair_id` vid samma modellrevision. Båda delarna läggs till atomärt i en revision, anger två instans-ID:n och exporteras som individuella steg. Det befintliga verktyget `undo` tar bort den senast monterade delen. MCP-provet monterar ett par hjulhus över vardera hjulaxeln på 60312-chassit efter att hjulen och däcken har monterats, samt två sidopaneler på separata fästen med 10 LDU indrag från den negativa sidans ankare. Det provar även att två individuellt giltiga placeringar avvisas som par när de kolliderar med varandra.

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

## Technic-axelhål och pinnar

`technic_primitives.py` läser axelhål som LDraw ritar med fyra kvartständer
eller med omkretsen av ett förminskat eller rundat hål (vinkelknutar, flera
kugghjul, runda 2×2-klossar och -plattor), och friktionspinnarna av typ 2 (61332, 42924) utifrån deras
ändkragar. Delar som FormBlocks redan läser får inget tillagt. Halvpinnen 61184
saknar pinnritning och har ett noterat fäste. Däcket 61481 får sitt säte från
fälgen det sitter på i LDraws färdiga hjul. När en axel
sitter exakt i ett hål bortser kollisionskontrollen från det material som
voxelmodellen fyller hålet med, upp till 6,5 LDU från axelns mitt. Utanför en
hålmynning där ingen LDraw-yta finns inom samma avstånd hela vägen ut är det
tomt, och fyllningen där räknas inte heller (`open_bores.py`), så att navets
drivaxel kan sticka in i mitten av fälg 15038. Kuggarnas
ingrepp och rörelse kontrolleras inte.
En stång (3,18 mm, som 30374) kan stickas in i ett axelhål var som helst längs
stången: den kläms mellan hålets fyra innerhörn (`bar_holes.py`,
`bar_hole_contact`). Stången ska gå igenom hela hålet.
49151, 64872, 65452, 65453 och 65746 finns inte i det officiella LDraw och visas
ungefärligt med sina tidigare gjutningar 18352, 57515, 92910, 92911 och 48496. Kulor och kulskålar
beskrivs under "Kulleder" nedan.
En axel med skåror, som 32062, läses som en enda axel i stället för korta stycken.
En axel får sluta inne i ett hål om minst 18 LDU av den sitter i (hela hålet om det är
grundare). Så kan två axlar mötas i en skarv som 59443, och en del kan sitta på änden av en
axel med stopp, där stoppet tar 2 LDU av sista studsen. Resten av hålet är ledigt för en
annan axel. Kollisionskontrollen och krocken mellan axlarna gäller som förut.
Ett två studs djupt pinnhål som vidgas i mitten, som i cylinderhuvudet 2850b, läses som två
hål om en stud. Varje ände tar en egen pinne, och kragen får bara ligga vid en yttre
mynning. Andra långa hål tar bara en pinne eller axel i hela hålets längd.
På en axel, pinne eller stång som är längre än hålet föreslår sökningen ändarna och mitten,
varje studs räknat från båda ändarna, och lägen dikt an mot det som redan sitter där. Andra
lägen går att montera med exakta koordinater.
I kollisionskontrollen räknas ett hål som tomt för en axel eller pinne som sitter exakt
i det, även där den förenklade kroppen har fyllt igen det (till exempel mitthålet i 32034),
liksom försänkningen för pinnens krage vid hålets mynningar.
Sökningen vrider även axlar och pinnar till vinklade hål (till exempel 32015), som inga
kvartsvarv kan rikta in. Kortas listan tas förslag från varje riktning i tur och ordning.

Kugghjul, snäckor och kuggstänger i ingrepp får överlappa i kuggarna, eftersom kollisionsmodellen inte kan väva dem i varandra. Allt annat kontrolleras som vanligt. Delens slag läses ur katalognamnet, och kuggarnas inbördes vinkelläge kontrolleras inte.

Svaren säger vilka hjul som går i ingrepp. `meshes_with` finns på kugghjul, snäckor,
kuggstänger och differentialhus i `find_placements`, `diagnose_placement`, `build_step`
och `inspect_model`, och listar de monterade delar som uppfyller tabellen nedan. En tom
lista betyder att delen inte driver något. Ett godtaget läge betyder alltså inte i sig att
hjulen når varandra. Delar utan fältet läses inte som kugghjul, till exempel kuggsegmentet
24121.

| Ingrepp | Krav |
| --- | --- |
| Kugghjul bredvid varandra | Parallella axlar på avståndet r1+r2 (±1 LDU), där r är 1,25 LDU per kugg |
| Koniska kugghjul och kronhjul | Axlar som korsar varandra, vart och ett på den andres delningsradie från korsningen (±3 LDU) |
| Snäcka och kugghjul | Vinkelräta axlar som passerar varandra på 10 LDU + kugghjulets radie (±1,5 LDU) |
| Kuggstång och kugghjul | Kugghjulets axel tvärs stången, delningsradien ovanför stångens delningslinje, 2,5 LDU under kuggtopparna (±2,5 LDU) |

Kuggstänger med kulled, dragkula eller hus ingår inte.

De gamla kugghjulen 3648a och 3648b (24 kuggar) och kopplingsdrevet 6542a (16 kuggar) har sina hål inskrivna för hand, eftersom LDraw ritar dem yta för yta. 6542a sitter löst på axeln och har därför ett runt hål.
