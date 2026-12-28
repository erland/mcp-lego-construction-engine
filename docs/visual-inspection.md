# Visuell inspektion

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


### Visuell modellinspektion via MCP

`preview_model(model_id, expected_revision, view="isometric")` returnerar ett riktigt MCP-bildblock (`image/png`) och ett textblock med modell-ID, revision, kameravinkel och bildstorlek. Använd verktyget efter betydelsefulla byggsteg för att kontrollera modellen visuellt, utan LEGO Renderer eller Modal. Bilden är normalt 640 × 400 pixlar; vid beräkningsgränsen provas 320 × 200. Om även det överskrider gränsen rapporteras ett fel. Med `large=true` får bilden modellens egna proportioner, beskuren med smal marginal och högst 1200 pixlar per sida (minst 240), så att till exempel en hög smal modell fyller bilden; klarar modellen inte den storleken provas 1000, 840 och 720 innan den vanliga används.

`camera={"azimuth_deg": 35, "elevation_deg": 25}` ger i stället en valfri
riktning, till exempel samma som i en byggbeskrivning. `azimuth_deg` räknas från
modellens framsida mot höger (90 är höger sida, 180 baksidan) och
`elevation_deg` uppåt (negativt underifrån, förval 25). Utan referensram räknas
LDraw −Z som fram. Projektionen är fortfarande ortografisk.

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

`preview_model` kan även läsa en explicit `historical_revision` i stället för aktuell
`expected_revision`, och isolera en monterad grupp med `submodel_id`. Se
[modellhistorik via MCP](web-portal.md#modellhistorik-och-monterade-delmodeller-via-mcp).
Vid historisk eller gruppvisning anges bildmåtten per vy i `images`.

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

`preview_changes(model_id, expected_revision, parts=[...])` visar ett
`build_step` (med eventuellt `repeat`) innan det byggs: godkända nya delar är
gröna, avvisade röda och befintliga grå. Svaret har `valid`, `diagnostics` och
numrerade `labels` med `ref`. Inget ändras.

`preview_changes(model_id, expected_revision, placement_ids=[...], views=["isometric", "top"])`
visar 1–4 redan godkända kandidater (även pair-ID från symmetrisökningen), med högst två kameravyer.
Varje vy returneras som ett MCP PNG-bildblock med numrerade rutor à 480 × 300 pixlar och samma
kamera, skala och utsnitt för alla alternativ. Metadata mappar rutans nummer och position till
placement-ID, typ, LDraw-positioner, orientering och verklig färg. Nya delar är rosa och befintliga
nedtonade i grått; sätt `highlight_new_parts=false` eller `dim_existing_parts=false` för originalfärg.
Kandidaterna jämförs separat mot samma oförändrade modell, inte som en gemensam montering.
Välj sedan en kandidat med `add_part`. Verktyget ändrar inte revision,
inventory eller kandidater. Okända, inaktuella eller duplicerade ID:n avvisas. Vid alltför komplex
geometri rapporteras ett fel; en förhandsvisning är inte en fysisk byggbarhetskontroll.

Samma `selection` kan användas för kandidatjämförelsen. Nya kandidatdelar
förblir synliga även utanför fokusområdet; cyan kopplingscentrum kan visas och
temporära kandidatmarkörer mappas till kandidatens delnummer i metadata. Inget
temporärt ID är en monterad instans.

`preview_changes(model_id, expected_revision, alternatives=[...], views=[...])` jämför upp till
fyra oberoende listor med samma `PartTransform`-parametrar som `transform_parts`.
Endast giltiga dry-run-alternativ visas, med verkliga validerade slutposer och
markerade ändrade instanser. Ogiltiga/tvetydiga alternativ returnerar diagnostik
utan bild. Numren motsvarar indataordningen även om alternativ saknas. Inget
sparas; välj ett alternativ och anropa `transform_parts` med aktuell revision.
Vid `add_part` (enskild del eller par) ger valfritt
`include_change_summary=true` monterade ID:n, färg, pose och faktiska kontakter
i samma mutationssvar. Transformering och byte har redan ändringsrader.
Bildkontroll utförs separat för att ett renderingsfel aldrig ska maskera lyckad commit.

### Inspektera en del och dess orienteringar

`preview_part` svarar också med `layout` för delen byggd med `facing=forward`,
mätt som `[right, up, forward]` i LDU från origo: omslutande låda,
`top_studs` och `underside_sockets` som `[kolumn, rad, höjd]` med samma kolumn
och rad som `on.stud` och `on.own_stud`, samt övriga kopplingar med ID och
riktning (till exempel en sidoknopp som pekar `forward`). `images=false` ger bara
metadata.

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

### Versionsbundna kopplingsadresser

Använd `preview_part(show_connectors=true)` för att identifiera en delprofils
kopplingar. Använd `inspect_model(include_connectors=true, instance_ids=[...],
expected_revision=...)` för att identifiera monterade kopplingar i modellen.
Det senare har paginering med högst 16 instanser per sida (standard 16);
upp till 128 kopplingar per profil visas, med explicit truncering.

- `connector_id` (t.ex. `c3`) betecknar en koppling i den effektiva,
  ordnade profilen. `profile_version` är SHA-256 av profilens geometri-ID,
  registrerade kopplingstypsversioner och källbaserade kopplingsdata (även
  härledda kopplingar, inklusive lokal axel, referens, längd och ordning).
  ID:t är stabilt inom samma profil och oberoende av modellpose och färg;
  kombinera alltid ID:t med versionen. För monterade delar behövs också
  `instance_id` och aktuell modellrevision. Ett ändrat profilhash innebär
  att adresser måste läsas om.
- `position_local_ldu` och `axis_local_ldu` avser delens lokala LDraw-ram.
  För monterade delar är `position_ldu` och `axis_ldu` transformerade
  till modellens råa LDraw-ram. `length_ldu` är kopplingens längd.
  `compatible_kinds` avser FormBlocks-registrets möjliga kopplingstyper,
  inte garanti för att varje kombination stöds av motorns slutposekontroll.
- `occupancy` beskriver observerad geometrisk mating enligt samma
  typregister och tolerans som snap-sökningen. `occupied` innebär en
  observerad matchning, `occupied_segment` en observerad matchning på
  en koppling med längdutsträckning (inte bevis på kvarvarande ledigt
  utrymme). `free` betyder att ingen sådan matchning hittades bland kända
  närliggande delar inom kontrollbudgeten; det är **inte** ett godkännande
  av en ny del, som fortfarande kan ha fysisk blockering eller filterfel.
  `unknown` används för katalogdelar, kandidater, delar med approximativ profil,
  otillräckliga källuppgifter och ofullständig kontroll. Okänt behandlas
  inte som ledigt. Detta är inspektion, inte ny mekanisk validering.
- Hål (`pin_hole`, `axle_hole`) har dessutom `hole_number`, räknat från 1
  längs den riktning där delens hål är mest utspridda i delens egen ram.
  Numret ändras inte med läge eller färg. `occupied_by` anger vilka
  instanser som sitter i ett upptaget hål. Kravet på en viss koppling anges
  fortfarande med `connector_id` från samma rad.
- `preview_model` med `selection={"number_holes_of": "<instance_id>"}`
  markerar den delen och skriver hålnumren i bilden; svaret listar raderna
  i `hole_numbers`. Högst 32 hål numreras, och valet kan inte kombineras med
  `show_connectors` eller andra markeringar. I `preview_changes` med `placement_ids` kan
  `candidate-1` anges för den nya delen.
- `connector_metadata` skiljer identifierad, partiell, saknad
  (`unavailable`) och ej identifierad (`not_identified`) metadata.
  `connectors_truncated` signalerar begränsning till 128 rader.

I `preview_part` och `preview_model` med kopplingsmarkörer får de första
32 kopplingarna en numrerad x-ray-etikett (`marker_number`); efterföljande
punkter visas fortfarande i cyan utan nummer, vilket redovisas med
`connector_labels_truncated`. Numren är lokala för bilden (i modellvyn
fortsätter de efter instansetiketterna); metadata mappar dem till samma
profilversion och kopplings-ID som inspektionen. Dolda delar ingår fortfarande
i modellens beläggningsobservationer; fokus/hide påverkar inte modellen.
En placeringskandidats tillfälliga kopplingsmarkörer har okänd beläggning.
Adresser kan anges som hårda krav för enskild placering; se
[krav på specifika kopplingar](placement-search.md#kräv-specifika-kopplingar-mcp-01b).

### Visuell feldiagnostik av exakt placering (MCP-02)

Ange `views` till `diagnose_placement` när en exakt delpose ser fel ut eller
avvisas och du vill se den. Pose, ankare och hårda filter (inklusive
kopplingskrav och byggregion) är desamma som utan bild; `suggestion_radius_ldu`
och `diagnostic_blocker_budget` är då 24 respektive 8 om inget anges. Exempel:

```json
{"model_id":"...","expected_revision":12,"part_id":"3024",
 "position_ldu":[-10,-8,-10],"views":["isometric","top"],
 "diagnostic_blocker_budget":8,"suggestion_radius_ldu":24,"max_alternatives":2}
```

JSON-metadata innehåller hela `diagnosis` från den vanliga validatorn.
Första numrerade bildrutan visar den begärda posen, även vid avslag;
följande rutor visar upp till tre verifierade närliggande förslag (standard
två). Rutorna delar kameravinkel, skala och utsnitt. Befintliga delar är
grå, begärd pose blå och halvtransparent (röntgenöverlägg även när den
skyms), verifierade förslag gröna. Överlappande färger blandas; använd
numrerade etiketter för att identifiera varje del. Röda delar är blockerare enligt motorns
solid-overlap-evidens; bärnstensfärgade delar motsvarar approximativt
geometriunderlag (inklusive slab fallback och formreferenser) eller
okänd geometri, inte bevisad solidkollision. Bilden visar delarnas
visningsmesh, inte uppmätta kollisionsvolymer.

Numrerade röntgenetiketter pekar på kända blockerare och på observerade
matchade/efterfrågade/blockerade kopplingscentrum. `tiles[].labels`
mappar etiketten till LDraw-position och ev. instans-ID och exakt
evidens. Kopplingsobservationer inklusive upptagen-status är observationer
av registrerade par, inte en separat placeringsvalidering. Begränsningar
i kollisionsskanning och observationer framgår av `diagnosis`;
etiketter begränsas till 16 blockerare och 12 kopplingsmarkörer per ruta.

Högst två vyer. Standardradius 24 LDU, budget åtta extra blockerarkontroller;
ange radius 0 eller max_alternatives 0 för att undvika sökning respektive
jämförelsebilder. Saknad visningsgeometri eller överskriden renderingsbudget
ger `preview_available=false`, `preview_error` och `image_count=0`;
diagnostiken finns kvar. Vid ogiltig begäran (t.ex. fel revision) gäller
ordinarie verktygsfel. Inga delar, lager, revisioner eller kandidat-ID:n
ändras. Sök alltid om ett förslag innan montering. Befintlig textdiagnostik
och transformationernas validerade förhandsvisningar är oförändrade.

`inspect_model(compact=true)` ger bara ID, del, färg och pose per del.
Underlaget för ungefärliga delar (`mechanical_reference`) utelämnas i
`inspect_model` och `list_parts`; `geometry_approximate` finns kvar och
`inspect_model(include_references=true)` ger underlaget.
