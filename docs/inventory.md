# Inventarium och delidentifiering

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

En Rebrickable-dellista kan skickas som text i `csv`, med rubrikerna
`Part,Color,Quantity` och valfri `Is Spare`. Färgerna är Rebrickables
nummer och översätts via den lokala katalogen; en färg utan entydig
LDraw-motsvarighet utelämnas och redovisas med namn. Lika rader summeras,
reservdelar hoppas över om inte `include_spares=true`, och `csv_summary`
anger lästa rader och antal så att summan kan stämmas av. Svaret saknar
`rows`.

Ett Rebrickable-nummer utan LDraw-rubrik godtas som samma LDraw-nummer när
katalogen ger just den delen det designnumret (3005), eller numret med
formbokstaven borttagen (3062b har design 3062). Raden märks då med
`design_number_evidence`.

Ange exakt en av `rows`, `set_number` eller `csv`. `include_rows=false`
utelämnar underlaget per rad.

Delar två formvarianter samma designnummer behåller setimporten den bokstav
setet anger (3070b, inte 3070a).

Saknas den begärda delen i lagret byggs det med samma del i samma färg under
annat nummer: samma nummer som ungefärlig rad, en formvariant enligt
Rebrickables `part_relationships` (typ M) eller en rad som motorn redan ritar
med den begärda geometrin (inte för tryckta delar). Svaret anger då
`substituted_part` med `requested`, `used` och `relation`. Det gäller
`build_step`, `find_placements`, `find_construction_options` med `part_id`,
`diagnose_placement`, `find_symmetric_placements` och `replace_parts`
(`substituted_parts`). En alternativdel (typ A) eller beståndsdelarna i en
sammansatt del byts inte, utan namnges i `in_stock_instead`. Setuppslaget använder senaste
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
att visa den modellbundna referensen. Exakt lösta rader behåller företräde. Se [modellbyggande med gjutformsreferenser](mold-build-inventory.md).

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
