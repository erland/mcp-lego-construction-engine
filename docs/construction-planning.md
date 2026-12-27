# Konstruktionsområden och byggmoment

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
lokal `ref`, `part_id`, färg och en av `on`, `position_ldu` eller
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

#### Bygg på en knopp i stället för koordinater

`on` sätter delen på en uppåtriktad knopp på en monterad del
(`instance_id`) eller en tidigare del i momentet (`ref`):

```json
{"ref": "spets", "part_id": "54200", "color": 2,
 "on": {"ref": "karna", "stud": [1, 0]}, "facing": "left"}
```

`stud` är `[kolumn, rad]` räknat åt höger och framåt från delens bakre
vänstra knopp, i modellens referensram (utan ram: höger = +X, fram = −Z).
`on.own_stud` väljer vilken av den nya delens knopphål som sätts där,
räknat på samma sätt efter vridning; standard är `[0, 0]`. `facing`
(`forward`, `back`, `left`, `right`) vänder delens framsida, för en
takbit den låga sidan. Delen måste ha ett knopphål på undersidan;
sidoknoppar, stänger och annat anges fortfarande med position. Poserna
kontrolleras precis som andra och returneras i svaret.

#### Upprepa runt en axel

`repeat={"count": 4}` (eller 2) lägger till vridna kopior runt en
lodrät axel genom `center_frame_ldu` `[höger, fram]` (standard ramens
origo), för alla rader eller dem i `refs`. Kopiorna heter `ref~2`,
`ref~3` och `ref~4`, räknas mot lagret och kontrolleras var för sig.
Ett moment rymmer högst 64 delar efter upprepning.

#### Avvisade moment

`diagnostics` listar upp till åtta avvisade rader (`diagnostic` är den
första). En kollision anger `blocked_by`, och rader där en ledig pose med
samma orientering finns inom 40 LDU får den som `nearby`.
Rader som byggde på en avvisad del får `depends_on_failed_ref`.

`build_step` svarar kompakt (ref, instans-ID och pose); `compact=false` ger
även kontakter och rotationer. `find_placements` har `compact=true` som
tillval. Med begränsat lager anger `remaining_parts` hur många delar som
finns kvar.

`on.under=true` hänger delen under en annan: `stud` räknas då över den
delens knopphål på undersidan (även rörlägen mellan knopparna, i halva steg)
och `own_stud` över den nya delens knoppar.

`steps` tar i stället för `parts` upp till åtta moment om 16 delar. Varje
moment blir en egen revision och ett eget byggsteg. Vid första avvisade
momentet stannar anropet: de tidigare sparas (när `dry_run=false`),
`failed_step` anger numret och `steps` innehåller de godkända. Senare moment
kan referera till tidigare `ref`.

#### Överblick: lediga knoppar och form

`list_free_studs(model_id, expected_revision, instance_ids=null,
direction="up", fits_part=null, from_plate=null, to_plate=null)` visar, per
höjd, de fästen där `fits_part` verkligen får plats (provas i fyra
vridningar): knoppar uppåt, eller med `direction="down"` lägen under delar.
Standarddelen är 1×1-platta uppåt och rund 1×1-platta nedåt. Svaret har en
textkarta (`character_studs` säger om ett tecken är en hel eller halv knopp)
och för varje del de `[kolumn, rad]` som går att använda i `on`. Högst 1024
fästen kontrolleras; `complete` säger om alla kom med.

`measure_model_profile(model_id, expected_revision, target=null)` ger bredd
och djup i knoppar per plattas höjd, räknat från modellens lägsta punkt.
Med `target` (rader med `from_plate`, `to_plate`, `width`, `depth`) får
varje intervall `width_difference`/`depth_difference`; positivt betyder för
brett. Måtten tas på delarnas omslutande lådor, så en takbit räknas med
hela sitt fotavtryck. Ingen bild med målformen inritad finns.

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
