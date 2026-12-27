# Placeringssökning och diagnostik

Längs en lång axel, pinne eller stång föreslår sökningen ändarna, mitten,
varje stud och lägen dikt an mot det som redan sitter där. Anges en position,
som filter eller önskemål (rå eller i modellens ram), provas även den platsen
längs skaftet. Koordinater får lämnas öppna med `null`.

Med `find_placements` anger `anchor_id` vilken befintlig del den nya delen ska ha kontakt med. Ange `position_ldu` för önskat delorigo med `position_tolerance_ldu` per axel (standard 0,001 LDU), eller `bounds_ldu: [[xmin, ymin, zmin], [xmax, ymax, zmax]]` för ett inklusivt område i modellkoordinater. Använd `quarter_turns` (0–3 runt modellens Y-axel) eller en niovärdig `rotation_ldraw` från en tidigare kandidat. Filtren kan kombineras och tillämpas före budgeten för kollisionskontroll och resultatgränsen. `filtered_out` räknar förslag som filtrerades bort under sökningen. `rejected` beskriver kontrollerade placeringar som avvisades. Övriga delar i modellen ingår fortfarande i kollisionskontrollen.


### Undersidesfästen på flera höjdnivåer

Plates med verkliga toppstuds får kandidater för standardplatthöga
undersidesfästen (8 LDU under respektive toppstud), både på det lägsta
monteringsplanet och på högre, försänkta monteringsplan. Samma
meshprov som för konsoler kräver fri insticksvolym, tak, anläggningsyta
och tillräckligt omslutande väggkontakt. Native-fästen och befintliga
rör-/hjulkopplingar bevaras. En fästkandidat måste fortfarande passera
ordinarie mekanisk validering vid sökning och montering.
Motorns modeller har ingen virtuell basplatta: lediga undersidesfästen
vid Y=0 får användas på samma sätt som på andra höjder. Verkliga
upptagna fästen och kollisioner avvisas fortfarande.

Exempel: 4488 har i lokala LDraw-koordinater två ursprungliga säten på
Y=16 vid X=10 och Z=±10, samt två kompletterade högre säten på Y=8
vid X=-10 och Z=±10. Med Y nedåt betyder det en höjdskillnad på en
plate. Båda nivåerna kan användas samtidigt. Regeln är generell för
kategorin Plate; den har även verifierats på 18677, 3172, 7797 och
7808, utan delnummerprofiler. Använd `preview_part(show_connectors=true)`
för att se kopplingspositioner, och `diagnose_placement` för att verifiera
en specifik pose. Regeln detekterar inte godtyckliga säteshöjder eller
undersidesfästen utan motsvarande kända toppstud.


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
verifierad placering. `no_compatible_connectors` betyder att motorn inte
har någon koppling alls mellan delen och de delar den får byggas på;
`connector_kinds` visar vilka kopplingstyper vardera sidan har. Sökningen ändrar inte monterade delar eller revision.

### Kräv specifika kopplingar (MCP-01B)

För en enskild del accepterar `find_placements` och `diagnose_placement`
`connector_requirements`, en lista med 1–16 hårda krav. Hämta monterade delars
kopplingsadresser med `inspect_model(include_connectors=true)` och den nya
delens lokala adresser med `preview_part(show_connectors=true)`.
Varje krav anger `target_instance_id`, `target_connector_id` och
`target_profile_version`. Ange även `source_connector_id` och
`source_profile_version` tillsammans om en specifik koppling på den nya
delen ska användas; annars får valfri verifierad koppling på den delen matcha.
Använd de exakta ID:n och profilversionerna från inspektionen.

Alla krav måste uppfyllas vid **samma slutpose**, utöver inventarium,
kollision, övriga filter och eventuell kontakt med uttryckligt ankare.
Om ankare utelämnas genereras förslag från de angivna målinstanserna;
precis position och monteringshöjd behöver inte anges. Krav på punktstuds
kan filtreras före mekaniska kontroller; andra kopplingsfamiljer verifieras
i slutposekontrollen. Sökningen är fortfarande budgetbegränsad och inte
uttömmande över alla tänkbara poser. Okänd, partiell eller inaktuell profil
och okänd eller inkompatibel explicit adress avvisas. Delar med approximativ
referensgeometri kan anges; svaret märks då som approximativt.

Varje kandidat och exakt diagnos redovisar `connector_requirements` med
`satisfied`, observerad `source_profile_version` samt respektive krav med
`status` (matched, missing eller not_verified) och `matched_source_connector_ids`.
En mekaniskt verifierad pose som missar ett krav är ogiltig och diagnosen
anger `required_connector_missing`. Råa matchningsobservationer är inte
tillräckliga; beviset kommer från den gemensamma slutposevalidatorn,
oberoende av den vanliga evidenslistans begränsning till 32 rader.
Rådgivande alternativ behåller också kraven.

Kandidat-ID:t binds till kraven och profilversionen. `add_part`
kontrollerar dem igen före montering och återger verifieringen i svaret;
ingen extra parameter behövs vid commit. Kandidater utan krav och
tidigare anrop fungerar som förut. Funktionen gäller enskild placering,
inte par, byggsteg eller delval. Delmodeller har motsvarande krav i
`find_submodel_placements`, se [delmodeller](submodels.md). Den bevisar inte fysisk monteringsväg.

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
Kollisionskontrollen avslutas normalt vid första blockerande paret och evidenslistorna
begränsas till 32 rader vardera. Kontrollen bevisar inte fysisk monteringsväg.

Vid ogiltig pose kan `suggestion_radius_ldu` (0–80) ge upp till tre verifierade
alternativ, rangordnade på avstånd och därefter orientering inom befintliga sökbudgetar.
`suggestion_search` anger filtrering, budget och eventuell avbruten sökning.
Alternativen har inga placerings-ID:n; sök vald pose på nytt innan montering.
Diagnostiken ändrar inte delar, revision, inventarium eller registrerade kandidater.


### Fördjupad, valbar sökdiagnostik (MCP-03)

Ange `diagnostic_limit` (0–6, standard 0) i `find_placements` för
`explanation`. Ordinarie kandidater, placerings-ID:n, rangordning,
avslagsräknare och sökbudgetar ändras inte. Samma sökförslag observeras
och högst ett exempel per avslagstyp och steg (filter/mekanik) sparas;
upp till sex exempel fördjupas med den befintliga exakta slutposekontrollen.
Ett representativt exempel är inte nödvändigtvis närmast den avsedda
positionen eller en uttömmande lista. Varje exempel har ursprungligt
`search_reason`, `stage` och en skrivskyddad `diagnosis` med pose,
orsaker, filter, kontakt- och kollisionsbevis. Avslagsräknarna behåller
sina ursprungliga grova kategorier; en detaljerad diagnos kan skilja
konservativ kollision från verifierad solidöverlappning.

`outcome` skiljer bland annat `no_proposals`, `all_proposals_filtered`,
`no_verified_placement`, `insufficient_inventory` och `search_incomplete`.
`work_budget_exhausted` skiljer pose-/förslagsbudget från att endast
resultatgränsen nåddes. `source_profile` och upp till åtta
`anchor_profiles` anger identifierad/partiell/saknad/approximativ profil
och registrerade kompatibla kopplingstyper (inte ett placeringsgodkännande).
`next_actions` ger maskinläsbara råd. Ogiltiga anropsparametrar och delar
som motorn inte stöder ger fortfarande fel som tidigare.

I `diagnose_placement` kan `diagnostic_blocker_budget` (0–32, standard
0) ange antalet **ytterligare närliggande instanser** som får
kollisionskontrolleras efter första blockeraren. Sökexempel använder
åtta extra kontroller vardera. Den första blockeraren och
giltighetsbeslutet bevaras; `evidence.collision_blockers` innehåller
observerade blockerare (max 32), `extra_collision_checks` anger
förbrukningen och `collision_scan_complete` anger om samtliga relevanta
grannar kontrollerades. Kontaktkontrollen körs fortfarande inte på en
kollisionsavvisad pose. `geometry_basis` skiljer solidöverlappning
från slab-fallback även för ytterligare blockerare.

Fördjupad exakt diagnos innehåller numeriska `filter_details`: faktiska
positioner, avvikelser, toleranser, rotationsvillkor, ankare och relativa
relationer. `connector_observations` återanvänder versionsbundna
inspektionsadresser för upp till fyra begärda eller blockerade kopplingar,
med högst 256 mating-jämförelser per observation. Observerad beläggning
är inte bevis för exakt mekanisk blockering; blockerade kopplingar
redovisas även i den befintliga evidensen. Inkompatibla registrerade
typer är inte samma sak som ockuperade kontakter.

När befintlig rådgivande sökning ger förslag visas exakta
`delta_ldu` och, om modellramen finns, `delta_frame_ldu` samt
målrotationen i `corrections` (exakt diagnos) eller
`advisory_corrections` (sökning). Endast den tidigare uttryckligen
markerade ursprungspositionen kan lättas i en söksuggestion;
`requires_explicit_filter_change` anger vilket krav klienten måste
ändra innan ny sökning. Alla andra krav behålls. Förslagen och
diagnostikexemplen saknar monterings-ID och ändrar inte modellen.

För faktisk bild av en exakt begärd pose, även vid avslag, använd
[`preview_placement_diagnosis`](visual-inspection.md#visuell-feldiagnostik-av-exakt-placering-mcp-02).
Den återanvänder samma diagnostik och hårda filter utan att ändra kandidaten.
