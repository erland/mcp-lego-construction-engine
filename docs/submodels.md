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
`add_submodel` kontrollerar huvudmodellens faktiska kvarvarande lager
per kanoniskt fysiskt del-ID/färg (eller äldre dellager) och förbrukar
hela delmodellens mängd i en enda revision. Konkurrerande utkast kan
inte överskrida huvudmodellens lager vid montering. LDraw-geometrin för
samma fysiska ID måste överensstämma mellan källa och mål.

## MCP-arbetsflöde

1. Bygg en del av huvudmodellen som blir monteringsyta.
2. Skapa ett utkast med `create_submodel`. Bygg utkastet med `seed_part`,
   `find_placements`, `add_part`, `inspect_model` och `preview_model`
   med utkastets eget modell-ID och revision.
3. `find_submodel_placements` får huvudmodellens ID/revision, utkastets
   ID/revision och en redan monterad ankarinstans. Välj vid behov en
   specifik ankarinstans i utkastet. Hårda positions-/rotationsfilter
   gäller utkastets lokala origo i huvudmodellens koordinater, råa LDraw
   eller dess definierade semantiska ram.
4. Motorn härleder en rigid transformation från kontaktförslag och
   använder den på varje del: T = föreslagen delpose × invers(lokal delpose).
   Alla delar kontrolleras mot huvudmodellen och varandra i en privat
   spatial index-kopia. Samtliga ursprungliga interna kontakter måste
   finnas kvar; minst en verklig kontakt måste finnas till målets ankare.
   Även om utkastets första del inte själv vidrör huvudmodellen kan en
   senare del skapa den externa kontakten. En kollision i en annan
   del än monteringsankaret stoppar hela kandidaten.
5. `preview_placements` visar den kompletta kandidaten. `add_submodel`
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

## Lagring och MPD

Gruppmetadata och instansmedlemskap sparas i befintliga modellsnapshots;
inga nya tabeller och ingen Compose-ändring krävs. Äldre snapshots utan
grupper återläses som tidigare. Duplicering skapar nya grupp- och
instans-ID:n. MPD-export innehåller ett separat FILE per monterad grupp
med lokala poser och interna byggsteg. Huvudmodellen har en enda
monteringsrad/byggsteg per grupp. Varje fysisk bit räknas en gång i
motorns BOM inklusive approximativa gjutforms-ID:n.

## Avgränsning och nästa steg

Första versionen stödjer ett monteringslager (inte nästlade
delmodeller), 1–32 delar per grupp och en rigid slutpose. Källutkast är
normala modeller och kan återanvändas om det finns lager. Ingen
kontinuerlig reservbokning, fysisk monteringsbana, LPub3D-layout,
automatisk identifiering av delmodeller från byggbeskrivningar eller
separat verktyg för att flytta/lossa en redan monterad hel grupp
ingår. Befintliga individuella delverktyg fungerar under de beskrivna
kontrollerna. Nästa steg: grupptransformation och demontering med
validering, följt av nästlade grupper och praktisk instruktionstestning.
