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
