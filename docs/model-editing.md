# Modellredigering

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
automatiskt. Jämför `suggested_alternatives` med `preview_changes`.
Vill du tillåta automatisk justering, ange
`snap: {"axes":["right","up","forward"]}`. Delar med asymmetriska utskott
kan behöva en sådan korrigering eller en explicit kopplingsbaserad pivot.
Delmodeller använder motsvarande centrum och snap för hela gruppen; se [delmodeller](submodels.md).
Likvärdiga alternativ ger `ambiguous_snap` vid explicit snap och högst fyra
verifierade alternativ med `resolved_changes`. Vid strikt rotation behålls
ursprunglig diagnostik och motsvarande förslag ges i `suggested_alternatives`. Välj en uttryckligen, eller precisera avsikten. Sökningen är begränsad
till 256 kandidatgrenar; vid `snap_search_limit` är `snap.complete=false`
och ingen ändring tillämpas. Sökningen är avgränsad till motorns stödda
kopplingsfamiljer och ursprunglig byggordning; den bevisar ingen fysisk
monteringsväg.

## Vinklingsbara sammansatta delar

`set_joint_angle` vrider andra halvan i en sammansatt del (LDraw Shortcut med
två delar och ett FormBlocks-gångjärn eller en vridskiva) kring en **lodrät**
axel: gångjärnsplattan `73983` och de hopmonterade vridskivorna `3680c01` och
`3403c01`. Hopmonterade lutande gångjärn (till exempel `3937c01`) avvisas;
bygg dem av lösa delar och använd `swing_parts`.

- Vinkeln är absolut i grader från delens källäge, positiv kring LDraw +Y.
  Delen är fortfarande en lagerpost; MPD-exporten skriver de två halvorna.
- Delar monterade på den rörliga halvan följer med. `fixed_side` väljer
  vilken halva som står still (`auto`: den som bär den tidigast byggda grannen).
- Ändringen avvisas om halvorna krockar (`joint_angle_blocked`), om en
  delkedja sitter i båda halvorna (`joint_bridged`) eller om något läge
  kolliderar. Kontrollera med `dry_run`; `undo` återställer.
- Bygg vidare med `find_placements` och `anchor_id`; förslagen följer
  halvans vinkel. Utelämna `quarter_turns` där, eftersom den är världsorienterad,
  och `anchor_region` bygger inte på halvans vinkel.
- Delar i en delmodell måste lossas först. Endast slutläget kontrolleras,
  inte rörelsen dit.

## Bygga på lutande delar

Knoppkontakt kontrolleras och föreslås i delens egen riktning, även när den
lutar (till exempel på ett klickgångjärn vid 112,5°) eller är vänd upp och ned.
Förslagen ligger rakt i underlagets knopprutnät; utelämna `quarter_turns`.

## Vrida delar kring en led

`swing_parts(model_id, expected_revision, instance_id, on_instance_id, rotate_deg)`
vrider delen `instance_id`, och allt som sitter på den, kring leden mot
`on_instance_id` (som står still). De två delarna måste röra varandra.

En regel gäller alla typer: en grupp kan vridas när alla kontakter till andra
sidan ligger på en och samma linje. Det täcker stång i klo, klickgångjärn,
sväng- och tippgångjärn, vridskivor, en del på en enda knopp och flera leder på
samma axel.

- `rotate_deg` är relativ, positiv kring svarets `axis_ldraw` genom `pivot_ldu`.
- Sitter en vägg i flera leder på **samma axel** vrids de tillsammans, även
  hopmonterade (`73983`, vridskivor), i båda verktygen. Varje led måste klara
  vinkeln. Leder på olika axlar låser varandra och ändringen nekas; kopplade
  länkage, där flera axlar rör sig samtidigt, stöds inte.
- `joint_locked`: delarna möts inte på en linje. `joint_bridged`: något annat
  håller ihop sidorna. Kollision eller tappad kontakt (till exempel ett
  klickgångjärn mellan två tandlägen) avvisar hela ändringen.
- Endast slutläget kontrolleras, inte rörelsen dit.
- Utelämnas `rotate_deg` ändras inget, och svaret ger `free_ranges_deg`: de
  relativa vinklar som godtas, provade var 7,5:e grad (`step_deg`). Ett
  intervall förbi 180 fortsätter, till exempel `[150, 210]`. Hinder mellan två
  provade vinklar syns inte.

**Fast del.** `set_mechanism(model_id, expected_revision, fixed=[...])` anger vilka
delar som står still, till exempel ramen. `swing_parts` och `set_joint_angle`
flyttar dem aldrig: en vridning som skulle göra det nekas med
`fixed_part_would_move`. Utan detta kan en vridning ta med sig hela ramen genom
ett länkage. Listan ersätts vid varje anrop, `[]` tömmer den, och
`inspect_model` visar den som `mechanism`. Den sparas med modellen och följer med
vid kopiering och återställning av en revision. `undo` ändrar den inte.
`transform_parts` påverkas inte. För en hopmonterad led väljer `auto` den sida
som bär den fasta delen.

**Glidande del.** En del som glider, till exempel en kuggstång, anges med
`set_mechanism(..., sliders=[{instance_id, axis_ldraw, min_ldu, max_ldu}])`,
eftersom det inte går att läsa ur kontakterna. Vägen räknas från där delen står
när den anges. `swing_parts(model_id, expected_revision, instance_id,
slide_ldu=...)` flyttar den relativt, tillsammans med allt som hänger ihop med
den fram till de fasta delarna, och svarar med `offset_ldu`. Glidaren får ligga
mot en fast del, som då styr den. `beyond_travel`: utanför vägen.
`held_by_fixed_part`: en medföljande del sitter i en fast del. Kollision eller
tappad kontakt nekar hela flytten. Båda listorna ersätts vid varje anrop.
**Löst placerad del.** En del i `build_step` med `loose: true` får stå på en
angiven position utan att röra något, till exempel en kuggstång i sin kanal.
Krockar nekas som vanligt, och delen får sedan flyttas eller glida utan kontakt.
Motorn kontrollerar inte att något bär den, så använd det bara avsiktligt.
`on` och ankare går inte att kombinera med `loose`. Med
`slides: {axis_ldraw, min_ldu, max_ldu}` anges delen samtidigt som glidare. En
löst placerad del markeras `loose` i `inspect_model`. En delmodell kräver
fortfarande att alla dess delar sitter ihop.

Finns det fasta delar drar en länk mellan två kulor inte med sig andra ändan.
Sidan där vrids i stället runt linjen där den möter de fasta delarna, så att
avståndet mellan kulorna består; av två lösningar väljs den närmaste. Svaret
listar vridningarna i `solved`. Så styrs till exempel båda hjulhållarna med en
flytt av kuggstången. En okänd vinkel löses per länk: `link_cannot_follow` när
fler leder måste röra sig, `link_cannot_reach` när länken inte räcker,
`link_side_locked` när andra sidan inte sitter på en linje och
`link_end_is_fixed` när andra kulan är fast. Bara en glidning flyttar länkar så;
en vridning med `swing_parts` räknar dem inte om.

**Stötdämpare.** LDraw ritar de längre dämparna både utfällda (`-f1`) och
hoptryckta. Det som står still och det som glider, och hur långt, läses ur de
två ritningarna, så `-f1`-delen går att trycka ihop: 9L tjock (79717) 20 LDU,
11L/9L (47373) 34, 9L (41475, 74741, 75348, 95292) och 11L (65151) 40, 10L
(63144, 76320) och 18L (67498) 60. 6,5L (76537, 76138, 73129, 41838, 89953,
89954) ritas bara utfälld och har 20 LDU, där kolvstången tar i cylinderns öga.
Rebrickable-nummer för en
dämpare leder till `-f1`-delen. Klossdämparen 2605 stöds inte, och inte heller
6L (111054), 14L (111053), 2909c04 och 76320c02, som saknar ritning i LDraw. `build_step` med `compression_ldu` monterar
dämparen hoptryckt, och `swing_parts` med `slide_ldu` på själva dämparen ändrar
längden (negativt är kortare). Hållen i båda ändar följer den en vridning och en
glidning: den vinklas och trycks ihop, annars `shock_beyond_travel`. En axel i
ett korshål i dämparen vrids med, om den inte är fast. Fjädrar ritas hoptryckta
i bild och MPD men ingår inte i krockkontrollen. `find_placements` föreslår bara
dämparen utfälld. Byggsidan trycker ihop och fäller ut en monterad dämpare, men
flyttar den inte hoptryckt.

**Universalknut.** 61903, 3712c01 och 575c01 kan monteras vinklade med
`bend_deg: [x, y]` i `build_step`: först kring korsets arm i den första gaffeln,
sedan kring den andra. Vinkeln mellan axlarna får vara högst 45 grader. Gränsen
är ett antagande, eftersom LDraw inte anger var gafflarna tar emot.
`find_placements` föreslår sedan den utgående axeln i samma vinkel. En monterad
knut vinklas om med `set_joint_angle` och `bend_deg`: det som sitter på den bortre
änden följer med, eller den nära sidan om den bortre hålls av en fast eller
tidigare byggd del (`fixed_side`). Sitter sidorna ihop på annat håll nekas
ändringen med `joint_bridged`. Motorn räknar inte hur ett varv på ingående axel
vrider den utgående.

**Rikta en knut.** Hellre än att räkna ut vinklarna kan du ge
`set_joint_angle` en `aim_instance_id`. Är det en annan universalknut vinklas
båda efter linjen mellan deras mittpunkter, så att en mellanaxel kan gå snett
mellan två förskjutna axlar. Annars måste delen ha ett hål vars linje går genom
knutens mittpunkt (`no_hole_points_at_joint`), vilket i praktiken kräver en del
som själv står snett. Svaret listar de raka axlar i lager som når båda, med
`placement_id` för `add_part`. Listan är tom när avståndet faller mellan två
axellängder: vinklarna sätts ändå, och knutarna behöver då flyttas.

**Länk mellan två kulor.** Sitter kulorna inte på länkens avstånd kan leden
ställas in så att de gör det. Ge `reach={ball_instance_id,
target_instance_id, distance_ldu}` i stället för `rotate_deg`, med 100 för
länkarna 2739a och 32005. `ball_instance_id` är delen med den kula som följer
med leden, också flera delar bort från den. Svaret ger de exakta vinklarna
(ingen, en eller två), om var och en godtas och `reachable`, närmaste och
längsta möjliga avstånd. Inget ändras; vrid sedan med vald `rotate_deg` och
sök länken med `find_placements`. `ball_not_carried`: kulan följer inte med.
`target_moves_too`: båda rör sig. Leder på samma axel räknas som en: ange
någon av dem. Bara en axel i taget löses; sitter den
rörliga sidan redan fast med en länk är leden låst.

**Tappar och fingrar.** Armbitarna (kategorin `Arm`, till exempel `3612`,
`6048`) sitter ihop med varandra och med `30230`/`30231`. Följande tappleder
har uppmätta fästen; sätt ihop delarna med `find_placements` och vrid med
`swing_parts`:

| Hållare | Vridbar del |
| --- | --- |
| dörrkarm `60596` | dörrarna `60616a`, `60616b`, `60621`, `60623` |
| fönsterkarm `60594` (en ruta per sida) | rutorna `60607`, `60608` |
| dörrkarm `4130` | dörren `4131` |
| dörrkarm `4071` | dörren `4072` |
| fönster `3853` | luckorna `3856`, `145` |
| takhållare `4315`, `4214` | biltaken `4213`, `2349a`, `2349b` och vindrutorna `2620`, `960` |

Dörrar med knopp upptill och fäste nedtill (till exempel `3189`, `3821`,
`3861b`) behöver inget eget ledfäste: montera dem på valfri knopp och vrid med
`swing_parts`. Dörrar som hängs inuti en karm utanför tabellen stöds inte
ännu. `4131` och `4072` har bara det
gångjärn som LDraws hjälptext anger, inte spegelvänt på andra sidan.

**Blommor.** Stjälken `3741a` har tre platser för blomman `3742`, lutade som
i LDraws `3741ac01`. Sök med `find_placements` och stjälken som `anchor_id`.

**Minidockor och häst** (kategorierna `Figure` och `Animal`). Bygg dockan
nedifrån: ben `92818`, `92819` eller `16925` på två knoppar, överkropp `92456`,
huvud `92198` och hår `92255`. Tryckta varianter fungerar likadant. Sadeln
`93086` sätts på hästens (`93085`) fyra knoppar. Träns, rosetter och föremål i
handen har inga fästen ännu.

**Kulleder** (Joint-8 och kulkopplingar) kan vridas kring valfri linje genom
kulan: ange `axis_ldraw`, till exempel `[0, 1, 0]`. Friktionsskålar med slits
begränsar hur långt skaftet kan luta. Skålens grepp närmast kulan räknas inte
som krock; större vinklar kan ändå nekas som kollision.

Svängleden i `3830`/`3831` har en egen fästprofil och passar inte ihop med de
tunnare `2429`/`2430`. Armskålarna i till exempel `30553` antas klicka i samma
lägen som motsvarande vanliga fingrar.

**Webbportalen:** välj *Vrid led* på byggsidan, klicka på delen som ska röra sig
och sedan på delen den sitter mot (samma del igen för en hopmonterad led), och
vrid i steg om 22,5°.
