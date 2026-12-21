# Modellbyggande med approximativa geometrireferenser

## Kontrakt

Exakt identitet har företräde. Approximativa referenser och partiellt
ändligt lager är standard i MCP; strikt läge väljs med båda flaggorna false:

1. `resolve_inventory(rows=[...])` läser den
   lokala Rebrickable-katalogen. Oupplösta Rebrickable-, element- och
   setrader kan få status `resolved_approximate` via direkta M-regler,
   belagd samma-delfamilj av design-ID:n, styrkta äldre designreferenser,
   färgspecifika rigida sammansättningar eller en unik direkt P-relation.
   Samtliga kända design-ID:n över alla färger beaktas konservativt.
   P kräver att källans egen LDraw-referens saknas; grunddelens tillgängliga
   externa och designreferenser måste överensstämma och identifiera en
   stödd, vanlig LDraw-del. Kedjor avvisas. Den avgränsade regeln för äldre
   designreferenser får också användas för en P-grunddel: direkt native
   nummer plus matchande särskiljande variantprofil (studtyp, panelvägg
   eller horisontell cliptyp); varje motstridig designreferens måste vara
   ett alias/flyttat nummer till en variant med direkt M-relation och
   styrkt alternativ profil i samma kategori. Explicita Rebrickable-
   referenser eller konflikter mellan direkta native-ID:n väljs inte bort.
   Regeln ändrar inte tidigare exakt lösta rader; en äldre designreferens
   i en sådan rad kan fortfarande behöva separat identitetsgranskning.
   Äldre fysiska färg-shortcuts kan återanvända stödd rigid geometri
   för ratt med fast svart rattdel eller standardhöft med ben.
   Den entydiga wrapperns referens och den moderna sammansättningens
   komponentfärger kontrolleras; nedre minifigurkropp kräver en explicit
   färgsyskonrelation via samma design-ID och stående grundgeometri.
   Höft och ben måste ärva samma fysiska LDraw-färg som den källangivna
   benfärgen; andra färger avvisas även vid modellskapande.
   Tryckförälderns geometri saknar originaltryck; evidensfältet
   `rendered_decoration: omitted` gör detta synligt. Förhandsvisningens
   metadata anger även `decoration_omitted_count` för synliga instanser.
2. Vid `ready_to_create=true`, använd `color_inventory` från svaret i
   `create_model`. Rapportera `omitted_rows` och `inventory_summary`.
   `complete=false` kan betyda användbart partiellt lager, aldrig att
   olösta delar har accepterats. Ändlig färginventering aktiverar tillåtna
   referenser som standard; uttryckligt false väljer strikt läge. Servern väljer
   och validerar geometrin på nytt; klienten kan inte injicera en donator.
3. Använd `part_id` från `list_parts` i alla bygganrop. En approximerad
   del har ett fysiskt, källspecificerat ID som `rebrickable:67688`, och
   separat `ldraw_id: 4488`. Lager räknas per fysiskt ID/färg även om
   flera varianter delar referensgeometri.

Modellen lagrar oföränderlig referens och källproveniens i befintlig JSONB-
snapshot. Inga nya databastabeller, externa nätanrop eller globala alias.
Geometrin används i samma validering för allt från seed, sökning,
diagnostik och parplacering till transformering, byte, återläsning och
visualisering. Vid ändring av katalogen migreras inte äldre modeller
automatiskt till en annan geometri. Modelldetaljer och export visar
original-ID; MPD använder tillgänglig LDraw-fil med ett metadatafält
`0 !LEGO_ENGINE MOLD_REFERENCE rebrickable:67688 4488 APPROXIMATE` före
delraden. För P används i stället
`0 !LEGO_ENGINE PRINT_REFERENCE rebrickable:<id> <parent> APPROXIMATE DECORATION_OMITTED`.
Andra verktyg som själva återskapar BOM från MPD kan visa
referens-ID:t i stället. Motorns BOM är auktoritativ för faktiskt lager.

## Verifiering

Den lokalt importerade CSV-katalogen gav tillgängliga referenser för
67688 -> 4488, 66897 -> 21445, 35336 -> 4176, 63783 -> 16968 och
42947 -> 18892. Tvetydiga 3660 förblir utan approximation.
Test med faktisk geometri: bygg en modell med 67688, anslut en
vanlig bricka och exportera original-ID separat från geometrin.
Automatiska tester verifierar standardläge och strikt läge, tvetydighet, misslyckad import,
separat lager, byte, undo, återläsning utan katalog, modellkopiering,
ägarisolering, bild och MCP-transport. Isolerad PostgreSQL verifieras
i GitHub CI.

Fysisk utbytbarhet eller fullständiga kopplingar garanteras inte.
Hela setinventariet kan hämtas via `resolve_inventory(set_number=...)`.
Partiellt lager tillåts endast med positiv accepterad mängd och utan
upptäckt katalogversionskonflikt. Utelämnade rader redovisas av uppslagningen
och ingår inte i modellens lager. Tryckreferenser garanterar inte visuell likhet.
