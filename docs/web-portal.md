# Privat webbportal

## Privat webbportal

Öppna tjänstens HTTPS-adress, exempelvis `https://lego.example.org/`. Logga in med samma Google-konto och allowlista som för MCP. Portalen återanvänder den befintliga Google-callbacken; ingen ny callback behöver konfigureras. Under **Mina modeller** visas modellerna med namn, antal monterade delar och, med PostgreSQL, när de senast ändrades. De kan sökas på namn eller början av modell-ID och visas sidvis. MCP och portalen läser samma ägarisolerade modellager. Ge modellen ett valfritt namn vid `create_model(name="Min bil")` eller ändra namnet i portalen. Namn visas även av `list_models` när de är satta. Klicka på en modell för detaljer och dellista.

Sidhuvudet har samma meny på alla inloggade sidor: **Modeller**, **Ny modell** och **Verktyg** (täckningsanalys och Rebrickable-katalogen). Byggsidan döljer menyn på smala skärmar. Knappar finns i tre utföranden: huvudåtgärd (fylld), övrig (vit) och farlig (röd). På pekskärm är knappar, fält och val minst 44 pixlar höga.

Webbinloggningen har en separat, säker HttpOnly-cookie; den kan inte användas som MCP-bearer-token. Med PostgreSQL lagras webbsessionen som en hash, med högst sju dagars giltighet, och överlever omdeployment. Allowlistan kontrolleras även för befintliga webbsessioner. Utloggning återkallar webbsessionen men ändrar inte MCP-inloggningen. Pågående Google-inloggningar behöver startas om om processen avbryts. Utan PostgreSQL är webbsessioner tillfälliga.

På detaljsidan kan du spara namn, duplicera modellen, ladda ned aktuell MPD och radera modellen permanent efter en separat bekräftelse. Duplicering skapar nya modell- och instans-ID:n och en oberoende kopia av inventory och delplaceringar, med revision 0. Namnbyte skapar en ny revision och ogiltigförklarar äldre placeringsförslag. Ändringar använder aktuell revision och CSRF-skydd; radering och duplicering är ägarisolade och tillgängliga via webben, inte via nya MCP-verktyg. En tom modell saknar MPD tills den har en monterad del. Namn lagras i befintliga modellsnapshots utan ny databasmigration.

Detaljsidan för en byggd modell har en interaktiv 3D-förhandsvisning med verklig LDraw-geometri från FormBlocks. Dra för att rotera, använd scroll, nypgest eller knappar för att zooma och återställ vyn vid behov. Piltangenter, +/− och Home fungerar också. Geometrin hämtas från samma tjänst, ägarisolerad och låst till aktuell revision. WebGL krävs; visningen använder opaka material och har en gräns på 500 000 trianglar. MPD och modellhantering fungerar även när förhandsvisningen saknas. Ingen renderingsserver, extern JavaScript-tjänst eller ny databas krävs. Modellöversikten visar automatiska miniatyrbilder (320 × 200 PNG) av samma geometri i en fast 3D-vy. Bilder hämtas först när de behövs, är ägarisolerade och låsta till modellrevisionen. De genereras lokalt på servern och återanvänds i en begränsad minnescache (128 bilder); efter omstart byggs de upp igen vid behov utan databasändring. Tomma modeller har en platshållare; mycket komplex geometri kan sakna miniatyrbild utan att modellhanteringen påverkas.


**Väntan.** Tar nästa sida mer än en kvarts sekund läggs en ruta ”Laddar…” över
sidan tills den visas; **Dölj** eller Esc tar bort rutan. Nedladdningar visar
ingen ruta. 3D-visningen har en egen ruta medan modellen hämtas, och bilder i
modellistan pulserar tills de har ritats. Det allra första anropet, innan någon
sida har visats, kan sidan inte markera.

## Ny modell

**Ny modell** på **Mina modeller** skapar en tom modell och öppnar byggvyn.
Välj **Delarna i ett LEGO-set** och ange setnumret (ändligt lager per del och
färg, som `resolve_inventory` via MCP) eller **Alla delar, obegränsat antal**.
Utan namn får en setmodell setets namn. Utelämnas delar, eller används liknande
geometri, visas det först och modellen skapas när du bekräftar. Setval kräver
att Rebrickable-katalogen är nedladdad på katalogsidan; saknas den sägs det
redan i formuläret.

## Delar

Modellsidan visar åtgärderna överst, med **Ändra** som huvudåtgärd, därefter
3D-vyn, namnet och delarna. Modell-ID och revision finns under **Detaljer**.
Tabellen visar 30 rader åt gången med **Visa fler**, och sök och filter ligger
kvar överst när man skrollar.

Det är en enda tabell med en rad per del och färg: bild, delnummer och
namn, färg, antal **I modellen** och, när lagret är ändligt, antal **Kvar**.
LDraw-färgkod, totalt antal och eventuell referensgeometri visas under **Mer**.
≈ markerar approximativ gjutformsgeometri. Med obegränsat lager listas bara
monterade delar, och ett lager utan färg ger en rad per del med **Valfri
färg**. Sidor för delmodeller och historiska revisioner använder samma tabell.

Sökfältet filtrerar på delnummer, namn och färg, och valen **Alla**, **I
modellen** och **Kvar** begränsar raderna. Filtret kräver JavaScript; utan det
visas hela tabellen. Del- och färgnamn kommer från LDraw och är på engelska.

Delbilderna ritas av servern ur samma LDraw-geometri som 3D-vyn
(`/parts/{del}/image?color={kod}`, inloggning krävs). Webbläsaren hämtar en
bild först när raden närmar sig skärmen och sparar den i ett dygn; servern har
de senaste 1024 i minnet.

## Manuell byggning

På en smal, stående skärm visar dellistan tre delar i bredd, och statusraden står
ovanför vyn om skärmen är hög nog. I en modell med lager per färg visas färgvalet först när en del är
vald, eftersom varje rad i listan redan har sin färg.

**Ändra** på en modells detaljsida (inte historiska revisioner)
öppnar en byggvy. Där klickar du på en monterad del för att ändra den. För att
bygga väljer du en del i listan och färg, och klickar på den monterade
del du vill bygga på. En orange spökdel, i samma färg som en markerad del, visar närmaste
verifierade placering (undantaget är **Placera löst**, nedan). En tom modell får sin första del med **Montera
första delen**.

Byggsidan fyller skärmen. Dellistan ligger till höger om vyn, eller under den
på en stående mobil eller smal platta, där **Delar** fäller ihop den. Där krymper listan medan en monterad del är markerad, så att vyn får plats. Verktygen
ligger ovanpå vyn: uppe till vänster **Vy ▾** med statusraden under,
uppe till höger **Pipett**, ångra (↶) och hjälp (?), och därunder **Montera**/
**Avbryt**. Flyttknapparna ligger nere till höger, vrid (⟲ ⟳) och
tippa (⤴ ⤵) nere till vänster, och de visas bara när de går att använda. När
ingen del är vald i listan ligger den valda delens färg, **Vrid led**, **Ta bort** och
**Flytta bara den här delen** i en rad under vyn.

Förslaget, eller den markerade delen, kan också **dras** dit du
vill ha den; drar du någon annanstans vrids vyn. Under draget följer delen (med
det som hänger på den) pekaren i webbläsaren, och när du släpper söks närmaste
giltiga plats, helst med samma vridning. Släpps den på en ovansida läggs den
ovanpå, annars behåller den sin höjd. Finns ingen giltig plats inom ett par
studs ligger delen kvar. Vid ett släpp söks bara de närmaste platserna: när fyra med samma
vridning är verifierade slutar sökningen, och nästa piltryck söker på nytt.

| Handling | Knapp | Tangent |
| --- | --- | --- |
| Nästa giltiga position | Vänster, Höger, Bort, Närmare | Piltangenter |
| Ovanför eller under | Upp, Ner | Page Up, Page Down |
| Vrid 90° runt lodaxeln | Vrid höger, Vrid vänster | R, Skift+R |
| Tippa framsidan upp eller ner | Tippa upp, Tippa ner | T, Skift+T |
| Montera / avbryt | Montera, Avbryt | Enter, Esc |
| Ångra senaste | Ångra senaste | Ctrl+Z |
| Ta bort markerad del | Ta bort | Delete |
| Vrida en led på markerad del | Vrid led, ±22,5° | L, komma, punkt |
| Lägga tillbaka vald del eller avmarkera | Avbryt | Esc |

**Rörliga delar.** För en markerad del finns **Står still** och **Skjut** i raden
under vyn. **Står still** gör att delen aldrig flyttas när en led vrids eller
skjuts. **Skjut** (G) öppnar glidverktygen: välj riktning (i sidled, höjdled eller
djupled, sett framifrån) och slag i studs åt vardera hållet, och tryck **Spara**.
**− Skjut** och **Skjut +** (komma och punkt) flyttar sedan delen en kvarts stud,
med det som sitter på den. Länkar och stötdämpare följer med som i MCP, när ramen
är angiven som stillastående. **Ta bort glidning** tar bort angivelsen.

**En ensam del.** Så länge modellen bara består av den första delen har den inget
att sitta fast mot och kan flyttas, vridas och tippas fritt. När andra delar sitter
på den söks nya platser mot dem, som för vilken del som helst.
**Vrid hela modellen** i menyn **Vy** vrider eller tippar allt ett kvarts varv,
med angivna glidleder, och går att ångra. Delmodeller måste först lossas.

En balk utan knoppar som monteras först ställs på sidan, med hålen mot framsidan.

**Kugghjul.** För ett markerat kugghjul, snäck eller kuggstång står det vid
**Vald del** vilka delar det är i ingrepp med, eller **inget ingrepp**. Motorn
bedömer avstånd och riktning, inte hur kuggarna står vridna mot varandra.

**Visa drivkedja** lyser upp allt som vrids tillsammans med den markerade delen
och tonar ner resten: kugghjul i ingrepp, axlar i korshål, universal- och
CV-knutar, differentialen som en enda krets, drivringen med det kopplingshjul den
är inskjuten i och däcket på sin fälg. Ett runt hål för inte vridningen vidare.
Vyn visar vad som hänger ihop, inte vridriktning eller utväxling.

**Stötdämpare och universalknut.** En markerad stötdämpare har **Tryck ihop** och
**Fäll ut**, fem LDU i taget upp till dess slaglängd. En markerad universalknut har
**Vinkla**: knapparna vrider vardera korsarmen 15 grader, **Rakt** återställer, och
det som sitter på den bortre änden följer med. **Rikta mot…** räknar i stället ut
vinklarna: tryck på den och klicka på den andra knuten (båda vinklas) eller på en
del med ett hål som pekar mot knuten. Passar en axel visas **Sätt dit axel**,
annars anges avståndet i studs. Båda måste vara monterade först, och
en hoptryckt dämpare eller vinklad knut fälls ut eller rätas innan den flyttas.

**Lös placering.** När en del är vald i listan och modellen har en första del finns
**Placera löst**. Klicket lägger då delen mot ytan du klickar på, utan att den
behöver sitta fast; motorn nekar fortfarande krockar och delar som är slut.
Piltangenter och flyttknappar stegar en halv stud, Upp och Ner en plate, och
vridknapparna vrider kvarts varv kring delens mitt. En monterad lös del visas som
**(lös)** och flyttas på samma fria sätt.

Byggvyn har inga lägesknappar. Vald del, ny eller monterad, visas med bild och färgval i raden under vyn. Väljer du en del i listan bygger du med den;
verktygen för monterade delar göms tills delen är monterad. Därefter är ingen
del vald, och du ändrar modellen igen. Välj delen på nytt, eller ta den med
pipetten, för att bygga en till.

Ett förslag flyttas när du klickar på en annan plats. Ett klick på förslaget
självt, **Montera** eller Enter monterar det. Väljer du en annan del i listan,
tar pipetten eller går tillbaka till modellen monteras det också. **Avbryt**
och Esc tar bort förslaget utan att montera och släpper den valda delen;
**Ångra** tar bara bort förslaget. Stängs fliken går förslaget förlorat.

Klicka på en monterad del för att ändra den. Samma knappar och tangenter som
när du bygger flyttar, vrider och tippar den. Flytt och färgbyte visas först
bara som förhandsvisning: **Montera** (eller Enter) sparar och avmarkerar
delen, **Avbryt** (Esc) går tillbaka till hur delen var och avmarkerar den, medan ångra
behåller den markerad. Går du
vidare, till en annan del, till listan, till **Vrid led** eller till modellen,
sparas ändringen. **Ta bort** och ledvridning sparas direkt.

**Vrid led** går att välja när delen har en
egen led eller själv kan vridas mot en annan del utan att modellens första del
följer med; kan den vridas mot flera klickar du på den andra delen.

Färglistorna visar för ett lager med färger bara de färger av delen som finns
kvar, med antal; en monterad dels nuvarande färg står alltid med. Utan sådant
lager kan alla färger väljas.

När du flyttar, vrider eller tippar en del följer det som bara hänger på den
med, som när du lyfter av en kloss med det som sitter på den. De delarna visas i
cyan. Det som stannar är det som sitter ihop med modellens första del (flyttar
du den: den största sammanhängande resten). Kryssa i **Flytta bara den här
delen** för att lämna de andra kvar; det går så länge allt fortfarande sitter
ihop efteråt. Lägen där något krockar eller hamnar i luften hoppas över.

En del kan bara tas bort när allt annat fortfarande sitter ihop utan den;
annars säger vyn vilken del som skulle hamna i luften. Delar i en monterad
delmodell lossas via MCP, och en del med egen vinklad led vrids tillbaka före
flytt. Ångra återställer en sparad borttagning, flytt eller färgbyte.

Riktningarna utgår från kamerans läge, snäppta till modellens axlar. En
vridning eller tippning går till ett halvt varv om ett kvarts varv inte går
att montera där; att
tippa en del kräver knoppar på sidan att fästa mot. Utan spökdel eller
markerad del, eller med Skift, vrider piltangenterna kameran. Dra för att
vrida, skift-dra för att flytta vyn och scrolla eller nyp för att zooma.

Delistan söker av sig själv när du slutat skriva. Den visar 24 träffar i
taget, **Visa fler** hämtar nästa, och **Kategori** låter dig bläddra; med
obegränsat lager visas klossar först. En textsökning söker i alla kategorier.
Med ändligt lager visas som standard bara **delar kvar**. Enkla delar kommer
före delar med tillbehör eller tryck. Varje träff har en miniatyrbild i den
valda eller lagerförda färgen; bilderna ritas i webbläsaren ur samma geometri
som byggvyn. **Pipett** (tangent I) väljer del och färg genom att klicka på en
redan monterad del.

Menyn **Vy ▾** har **Framifrån**, **Bakifrån**, **Från vänster**, **Från
höger**, **Uppifrån** och **Underifrån** (tangent 1–6), som visar hela modellen
rakt från det hållet. Framsidan är modellens `forward` om en referensram är
satt, annars LDraws −Z. **Återställ vy** (Home) går tillbaka till den sneda vyn. Medan en sökning
eller ändring pågår visas **Arbetar…** över byggvyn. Byggvyn ritar LDraws
kantlinjer, mörkare än en ljus del och ljusare än en mörk, så att knoppar och
rör syns även rakt uppifrån och underifrån.

Förslagen kommer från samma placeringssökning, inventory- och
revisionskontroll som MCP använder, och bara motorns kandidat-ID kan
monteras. Delar utan stöd för kontakt i motorn kan därför inte placeras
manuellt heller. Sökningen täcker ett litet område kring klicket (högst 256
förslag och 384 mekaniska kontroller); vyn säger till om allt inte hann
prövas. Närliggande sökningar återanvänder redan gjorda kontroller så länge
modellen är oförändrad. Ändras modellen på annat håll, till exempel via MCP, laddas den om.

**Ångra senaste** använder motorns vanliga `undo`: den kan också ångra en
ändring som gjorts via MCP. Dra-och-släpp och montering av delmodeller ingår
inte. Byggvyn hämtar
geometri en gång per del och färg och har därför inte detaljsidans
triangelgräns för hela modellen.

## Versionshistorik

När PostgreSQL är konfigurerat visas **Versionshistorik** på modellens
detaljsida. Listan visar sparade revisioner från nyast till äldst,
modellnamnet vid revisionen, delantal och sparad tid. Klicka på en
revision för att se dess 3D-modell och inventory eller ladda ned
en MPD med revisionsnummer i filnamnet. Äldre revisioner är skrivskyddade
och kan inte ändras eller raderas separat. De kan däremot användas som
källa för två uttryckliga åtgärder:

- **Skapa kopia från revision:** skapar en ny modell på revision 0 med
  samma sparade innehåll och ett namn med revisionssuffix. Modell-,
  delinstans-, monterad delmodell- och byggstegs-ID:n förnyas, inklusive
  interna kontakthänvisningar. Originalet och dess historik påverkas inte.
- **Återställ revision:** bekräfta vilken tidigare revision som ska bli
  aktuell. Motorn sparar det historiska modelltillståndet (inklusive
  modellnamn, lager, referensram, delmodeller och konstruktionsutrymme)
  som nästa revision av samma modell. Alla tidigare revisioner, även
  den som ersätts, finns kvar. Instans-ID:n bevaras i återställd modell.
  Tillfällig transform-undo och placeringskandidater återanvänds inte.
  Om aktuell revision ändras mellan bekräftelsen och utförandet avvisas
  åtgärden; användaren måste granska och bekräfta på nytt.

Båda åtgärderna kräver egen modell, webbautentisering och CSRF-skyddad
POST. De använder befintlig lagring och revisionskontroll utan ny
databasmigration. Återställning är återanvändning av tidigare accepterat
tillstånd – inte ny mekanisk verifiering. Befintliga aktuella
revisionslänkar fortsätter att avvisa inaktuella revisionsnummer.

Migrering 4 fyller på historiken med den senaste revision som finns
för varje redan sparad modell och markerar den som införd vid migrering.
Tidigare överskrivna tillstånd kan inte återställas. Varje efterföljande
lyckad revision sparas, inklusive revision 0 för nya modeller.
Visningsgeometri och MPD skapas från historiskt tillstånd med den
LDraw-katalog som är installerad vid visningstillfället; historiken
arkiverar inte äldre katalogfiler.

Modellens historik är ägarisolerad och raderas tillsammans med modellen.
Paginering visar högst 20 revisioner åt gången. Processlokala modeller
utan PostgreSQL har ingen permanent versionshistorik.


## Monterade delmodeller och källutkast

En delmodell som monteras med `add_part` blir en självständig,
validerad kopia i huvudmodellen. Delar och nästlade grupper får egna
instans-ID:n. Källmodellen är ett fristående original; ändringar i
den monterade kopian (t.ex. färg- eller delbyte) uppdaterar inte källan,
och ändringar i källan sprids inte till andra huvudmodeller.

Öppna **Monterade delmodeller** på en huvudmodell eller en sparad
revision och klicka på gruppens namn. Sidan visar en separat 3D-vy
med endast gruppens faktiska delar inklusive undergrupper, en
deltabell och länkar till nästlade grupper. Visningen hämtas från
huvudmodellens aktuella eller historiska revision, aldrig från
källmodellen. Källans ID och revision vid montering visas som
proveniens, inte som en aktuell revisionsangivelse för gruppen.
Sidan fungerar även om originalet har raderats. Monterade grupper
har inte egna revisionsserier; deras ändringar hör till huvudmodellens
versionshistorik.

I **Mina modeller** märks nya modeller skapade via `create_submodel`
som **Delmodellutkast**. Ursprunglig huvudmodell och revision lagras
som proveniens i snapshoten, utan ny databasmigration. En separat
modell som refereras som källa av någon nuvarande monterad grupp
märks **Källmodell till monterad delmodell**, även om den saknar
utkastsproveniens (inklusive äldre modeller). En modell kan ha båda
rollerna. Ingen modell döljs eller flyttas automatiskt; äldre
aldrig monterade utkast kan inte identifieras säkert. En kopierad
modell är en fristående modell och ärver inte utkastets ursprungliga
föräldrareferens. Befintliga monterade grupper behåller sina
källreferenser. Märkningen baseras bara på ägarens aktuella modeller,
inte historiska referenser. MCP:s modellista får samma metadata när
`include_roles=true` anges; standardlistan är oförändrad.


## Modellhistorik och monterade delmodeller via MCP

MCP återanvänder portalens ägarisolerade snapshots och revisionskontroll.
De viktigaste funktionerna för en modellbyggare är:

| Verktyg | Användning |
| --- | --- |
| `list_model_revisions(model_id, limit=20, before_revision=null)` | Lista sparade revisioner från nyast till äldst, inklusive aktuell revision, namn, sparad tid och delantal. Använd sista revisionsnumret som nästa sidas exklusiva cursor. |
| `inspect_model(model_id, historical_revision=12)` | Läs den sparade modellen, även med befintliga instans-/områdesfilter och kopplingsinspektion. |
| `compare_model_revisions(model_id, from_revision=12, to_revision=19)` | Visa bara det som skiljer: tillagda, borttagna och ändrade delar (del, färg, läge, rotation, ledvinkel, delmodell och kontakter). Högst 128 rader per lista, totalerna står i `counts`. Passar efter ändringar i webbgränssnittet. |
| `preview_model(model_id, historical_revision=12)` | PNG av en äldre revision med vanliga vyer och visuell selektion. |
| `export_model(model_id, historical_revision=12)` | MPD, BOM och hash från historiskt tillstånd, med revisionsnummer i filnamnet. |
| `copy_model_revision(model_id, source_revision=12)` | Skapa en oberoende modell på revision 0; originalet ändras inte. Med `add_inventory` (rader som i `color_inventory`) läggs delar till i kopians lager, så att bygget kan fortsätta; `allow_mold_references=true` godkänner ungefärlig geometri för tillagda delar som saknar egen. |
| `restore_model_revision(model_id, expected_revision=19, source_revision=12)` | Ersätt aktuellt tillstånd med revision 12 som ny revision 20. Revision 19 sparas fortfarande. |
| `list_models(include_roles=true)` | Visa dessutom `draft_origin` och `mounted_source`, även när rollen saknas (null/false). |
| `inspect_model(model_id, expected_revision=19, submodel_id=...)` | Läs faktiska delar, instans-ID:n, BOM, föräldragrupp, undergrupper och källproveniens i huvudmodellens revision. Stödjer även `historical_revision`. |
| `preview_model(model_id, expected_revision=19, submodel_id=...)` | Visa endast den monterade gruppen inklusive undergrupper i huvudmodellens koordinatsystem. Samma urval/vyer fungerar historiskt. |

`export_model` ger även `download_url` när portalen är på: adressen där den
inloggade användaren laddar ner samma MPD-fil, och `model_url` till modellsidan
(eller till den historiska revisionen). Med `include_mpd=false` utelämnas
filtexten ur svaret.

Ange inte både `expected_revision` och `historical_revision`. Historiska
svar märks med `historical_revision`. Vanliga anrop fortsätter att avvisa
felaktiga aktuella revisioner; inspektion utan revision läser som tidigare
aktuell modell. Historikfunktionerna kräver PostgreSQL. Ingen ny katalog
arkiveras. Vid återställning kontrolleras aktuell revision atomärt,
hela tidigare tillståndet återanvänds och temporära kandidater/undo
rensas. MCP markerar återställning som en destruktiv ändring även om
historiken finns kvar; kopiering är ett säkrare alternativ för att prova
en annan byggväg. Återställ aldrig automatiskt en modell på grund av en
enskild avvisad placering.

En monterad delmodell är **inte** ett separat muterbart modell-ID.
Ändra dess faktiska delar med huvudmodellens ID, aktuella revision och
instans-ID:n från inspektionen. Använd `transform_parts` med `submodel_id` för gruppen som
helhet. Gruppvyn återger även historiska grupper vars källutkast har
raderats; vid kopplingsmarkeringar används hela huvudmodellens
kopplingsindex, även när övriga delar inte syns i bilden.
Äldre revisioner kan inte redigeras direkt.

Modellnamnbyte, vanlig duplicering och permanent radering förblir
portalåtgärder. Ingen automatisk synkronisering av monterade grupper
med sina källutkast införs.

## Testkör

På modellsidan öppnar **Testkör** (bredvid 3D-visningen) en vy där man provar hur
modellen rör sig. Inget i modellen ändras och ingen ny version sparas.

1. **Välj vad som står still** och klicka på till exempel chassits delar. Det som
   är angivet som fast på byggsidan är förvalt.
2. Klicka på delen att dra i, till exempel ratten eller ett hjul. Kan den
   vridas kring flera axlar ritas de som färgade linjer över modellen. Peka på en
   linje för att se vad som rör sig och klicka för att välja. På pekskärm trycker
   man en gång för att se och en gång till för att välja.
3. Något som vrids körs med **Spela** eller stegas med **⟲ Bakåt** och
   **⟳ Framåt**, så många varv man vill; nästa bit räknas medan den förra spelas.
   En glidled dras med reglaget. Där rörelsen tar slut står varför, och delarna
   som tar emot markeras.

En del med hål på en axel kan skjutas längs den direkt, via dubbelpilen. Andra
glidleder måste anges på byggsidan innan de kan skjutas, även en kuggstång som
ett drev ska flytta. Kugghjul, snäckor och kuggstänger i ingrepp driver
varandra med rätt riktning och utväxling. Rörelsen räknas i steg om 5 grader eller
2 LDU och visar bara geometri, inte krafter. Universalknutar är stela.
