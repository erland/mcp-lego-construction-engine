# Delmodeller: separat konstruktion och atomär montering

## Behov och vägval

Vid t.ex. byggandet av 60383 skapas en liten modul utanför modellen och
monteras först när den är färdig. Att tvinga klienten att placera varje bit
direkt i huvudmodellen gör det svårt att hantera lokala koordinater och
en gemensam monteringsrotation.

Vi väljer en modell som separat arbetsyta, i stället för en ny specialtyp
av LEGO-del eller en ny geometrimotor. En delmodell är en vanlig modell
med egna lokala LDraw-koordinater, egen revision och samma byggverktyg.
Vid montering kopieras den valda revisionens delar in i huvudmodellen som
en grupp. Kopian är oberoende av källans framtida ändringar eller radering.

## Inventarium och ansvar

`create_submodel(model_id, expected_revision, name)` tar en ögonblicksbild
av kvarvarande lager, tillåtna delar och modellbundna gjutformsreferenser.
Ingen kvantitet reserveras i huvudmodellen ännu. Draftens egna bygganrop
kan därför använda lagret separat, utan att förbruka det två gånger.
`add_part` kontrollerar huvudmodellens faktiska kvarvarande lager
per kanoniskt fysiskt del-ID/färg (eller äldre dellager) och förbrukar
hela delmodellens mängd i en enda revision. Konkurrerande utkast kan
inte överskrida huvudmodellens lager vid montering. LDraw-geometrin för
samma fysiska ID måste överensstämma mellan källa och mål.

## MCP-arbetsflöde

1. Bygg en del av huvudmodellen som blir monteringsyta.
2. Skapa ett utkast med `create_submodel`. Bygg utkastet med `build_step`,
   `find_placements`, `add_part`, `inspect_model` och `preview_model`
   med utkastets eget modell-ID och revision.
3. `find_submodel_placements` får huvudmodellens ID/revision, utkastets
   ID/revision och en redan monterad ankarinstans. Välj vid behov en
   specifik ankarinstans i utkastet. Hårda positions-/rotationsfilter
   gäller utkastets lokala origo i huvudmodellens koordinater, råa LDraw
   eller dess definierade semantiska ram.
   Med `connector_requirements` bestäms exakt vilka kopplingar som ska göras:
   `source_instance_id` är en del i utkastet, `target_instance_id` en del i
   huvudmodellen, och kopplings-ID och profilversion hämtas med
   `inspect_model(include_connectors=true)` i respektive modell.
   `source_connector_id` med `source_profile_version` är valfria. Alla krav ska
   gälla i samma läge och kontakt med ankaret krävs fortfarande. Även delar med
   approximativ profil kan anges. Kraven kontrolleras igen vid montering.
4. Motorn härleder en rigid transformation från kontaktförslag och
   använder den på varje del: T = föreslagen delpose × invers(lokal delpose).
   Alla delar, även delar i nästlade grupper, kontrolleras mot huvudmodellen och varandra i en privat
   spatial index-kopia. Samtliga ursprungliga interna kontakter måste
   finnas kvar; minst en verklig kontakt måste finnas till målets ankare.
   Även om utkastets första del inte själv vidrör huvudmodellen kan en
   senare del skapa den externa kontakten. En kollision i en annan
   del än monteringsankaret stoppar hela kandidaten.
5. `preview_changes` (med `placement_ids`) visar den kompletta kandidaten. `add_part`
   kontrollerar båda revisionerna, lager och mekanik igen före atomär
   montering. Sökning är begränsad (max 32 delar, 4096 förslag,
   64 kontrollerade transformationer, 16 svar) och rapporterar om den
   inte är uttömmande. Ny delmodellsökning eller ändrad huvudrevision
   ogiltigförklarar tidigare gruppkandidater.
6. Huvudmodellens delar får egna nya instans-ID:n och grupp-ID; det
   går att fortsätta fästa vanliga delar på dem. `inspect_model` och
   portalen visar grupper. `undo` tar bort hela senast monterade gruppen
   och återför dess lagerkvantitet. Vanliga deländringar/transformer
   behåller grupp-ID och kontrollerar att gruppen förblir sammanhängande
   och förankrad. Källmodellen påverkas inte.

## Montera med `on`

`build_step(submodel=...)` monterar ett utkast utan sökning, på samma sätt som
en enskild del placeras:

```json
{"submodel_id": "...", "submodel_revision": 3,
 "on": {"instance_id": "<del i huvudmodellen>", "own_instance_id": "<del i utkastet>",
        "connector": "c3"}}
```

- Med `connector` (sidoknopp, clips, stång, hål) vänds utkastet så att den
  delens koppling möter målets. `angle_deg`, `own_connector` och `offset_ldu`
  fungerar som för en del. Vinklarna räknas för delen så som den sitter i utkastet.
- Utan `connector` används `stud`, `own_stud`, `under` och `facing`; `facing`
  vrider hela utkastet relativt hur det byggts.

Samma kontroll av hela delmodellen körs som vid sökning, och kravet på just den
valda kopplingen gäller. `dry_run` (standard) ändrar inget, och
`preview_changes(mount=...)` visar utkastet i avsett läge, rött om det avvisas.

## Flytta, rotera eller lossa monterad grupp

Använd det monterade `submodel_id` från `add_part` eller
`inspect_model`, inte det ursprungliga utkastets modell-ID.
`transform_parts` med `submodel_id` och `transform` använder samma semantiska ram, kvartsvarv,
LDU-translation och studförflyttning som `transform_parts`. Standardpivot
är centrum för den kombinerade geometriska begränsningsboxen, beräknad
från alla medlemmars lokala bounds i första medlemmens koordinatsystem,
inklusive nästlade grupper. Ett explicit `transform.pivot_instance_id`
behåller tidigare beteende (den valda medlemmens origo);
`pivot_local_ldu` anger en punkt i vald medlems lokala LDraw-ram
(första medlemmen om ingen anges). Vid rotation redovisas
`pivot_local_ldu`, `previous_pivot_position_ldu` och vid giltigt slutläge
`pivot_position_ldu`. En gemensam rigid deltapose används för alla
medlemmar: T = ny pivotdelpose × invers(gammal pivotdelpose).
Ingen individuell snap eller automatisk flytt av andra delar.

Vid ogiltig ren rotation söker motorn närliggande översättningar av
hela den roterade gruppen inom 20 LDU på alla tre ramaxlar.
`suggested_transform` eller `suggested_alternatives` innehåller exakta
transformobjekt som kan förhandsvisas eller tillämpas vid samma revision.
`suggestion_search` anger fullständighet och budget. Ingen flytt sker
utan nytt anrop. Explicit `snap` använder samma axlar och gränser som
för enskilda delar (standard uppåt/nedåt, 20 LDU; maximalt 80 LDU).
Bästa giltiga grupptranslation väljs efter minsta kvadrerade avstånd,
därefter flest bibehållna och totala externa kontaktinstanser.
Vid likvärdiga bästa poser returneras upp till fyra alternativ med
`resolved_transform`; vid ofullständig sökning eller tvetydighet
tillämpas inget. Ett lyckat snap returnerar `resolved_transform` och
`snap.delta_frame_ldu`; om gruppen redan är där görs ingen mutation.

Sökningen härleder kandidattranslationer från externa kopplingar till
tidigare, icke-medlemmar, och använder samma slutposevalidator för hela
modellen. Kandidatgränserna är 4096 kopplingsförslag och 64 validerade
poser. Inga interna relativa poser ändras; stöd är begränsat till
motorns verifierbara kopplingsfamiljer och ursprungliga byggordning.

Exempel:

```json
{
  "model_id": "parent-model-id",
  "expected_revision": 5,
  "submodel_id": "mounted-group-id",
  "transform": {
    "rotate_y_deg": 180,
    "translate_frame_ldu": [20, 0, 0]
  },
  "dry_run": true
}
```

`preview_changes` med `submodel_id` och `transform` visar den validerade slutgeometrin med
gruppen markerad. En ogiltig begäran returnerar diagnostik, inte en
felaktig bild eller delvis uppdaterad modell.
Förflyttning inkluderar alla undergrupper och behåller grupp-ID, instans-ID, lager, interna relativa
poser och tidigare verifierade interna kontakter. Den kan få nya
externa kontakter men måste förbli ansluten till huvudmodellen.

`detach_submodel(model_id, expected_revision, submodel_id, dry_run)`
tar bort alla gruppmedlemmar tillsammans och återför exakt deras
fysiska lagerförbrukning. Samma befintliga slutposevalidator spelar
om monteringsordningen från första påverkade del och kontrollerar
alla kvarvarande delar och grupper. Om en senare del/grupp blir
okopplad eller en kollision/okänd geometri upptäcks avvisas hela
begäran. En oberoende senare del lämnas orörd. Det är inte en
automatisk kedjedemontering eller ett bevis för fysisk insättnings-
eller uttagsbana.

Båda operationerna är atomära, stödjer testkörning utan revisionsändring
och återställs som en enhet med `undo` även efter omstart. Ångring
återställer exakta tidigare poser, kontakter, gruppmetadata och lager.
Den befintliga historiken för enskilda transformer/replacements
förblir bakåtkompatibel. Inget separat utkast skapas vid lossning,
och källmodellen påverkas inte. Efter lossning kan befintligt
källutkast monteras igen om det finns kvar, eller lossningen ångras.

## Nästlade delmodeller

Samma byggflöde kan användas rekursivt: skapa ett utkast för en
delmodell, bygg dess första del, skapa ett mindre utkast från den och
montera det med ordinarie delmodellverktyg. Montera sedan den yttre
delmodellen i huvudmodellen. Motorn kopierar hela hierarkin, inte
referenser till levande källmodeller. Gruppernas nya ID:n är lokala till
målmodellen och alla submodellers källrevisioner bevaras.

`inspect_model.submodels` är en lista där en inre grupp har
`parent_submodel_id` som pekar på den direkt omslutande gruppen.
`instance_ids` och `piece_count` inkluderar alla fysiska delar i gruppens
underträd. De enskilda bitarnas `submodel_id` anger den innersta gruppen.
Överlappande gruppräkningar är därför inte en BOM: lagret förbrukas per
fysisk del exakt en gång. Portalen visar vilken grupp som omsluter varje
delmodell.

Valideringen bevarar alla tidigare kontakter vid montering. Vid redigering
måste varje inre grupp ha en verifierad kontakt inom sin direkt
omslutande grupp, även om den också berör delar utanför den. En inre grupp
kan monteras via en senare del (dess första del behöver inte ha kontakt
med yttergruppen), men får inte bli frikopplad från sin egen byggkontext.
Flytta eller lossa ett helt underträd med dess grupp-ID, eller välj ett
inre grupp-ID för att ändra endast den mindre modulen. Ångring av senaste
montering tar bort hela den monterade hierarkin; ångring av lossning
återställer den. Källmodeller kan ändras/raderas utan att kopior påverkas.

## Lagring och MPD

Gruppmetadata och instansmedlemskap sparas i befintliga modellsnapshots;
inga nya tabeller och ingen Compose-ändring krävs. Äldre snapshots utan
grupper eller föräldra-ID återläses som tidigare. Duplicering skapar nya
grupp- och instans-ID:n och remappar hierarkin.
MPD-export innehåller ett separat FILE per monterad grupp med lokala
poser och byggsteg. Varje nivå refererar endast till sina direkta
delar och undergrupper. En monterad undergrupp utgör ett steg i den
omslutande gruppen; dess egna steg bevaras i dess FILE. Vid uppackning
måste världsposerna motsvara motorns fysiska modell och BOM räknar
varje bit en gång inklusive approximativa gjutforms-ID:n.
LEGO Renderers preflight kontrolleras med nästlad export i CI;
PDF-layout och praktisk fysisk montering är separata acceptanstester.

## Avgränsning

1–32 fysiska delar per monterad grupp inklusive alla undergrupper,
högst 31 monterade nivåer (Renderer tillåter 32 FILE-nivåer inklusive
huvudmodellen), och en rigid slutpose. Källutkast är normala modeller
och kan återanvändas om det finns lager. Ingen kontinuerlig
reservbokning, fysisk monteringsbana, LPub3D-layout, automatisk
identifiering av delmodeller från byggbeskrivningar eller
kedjedemontering ingår.
