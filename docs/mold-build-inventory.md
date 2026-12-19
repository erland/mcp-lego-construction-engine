# Valbart modellbyggande med gjutformsreferenser

## Kontrakt

Exakt inventarieupplösning förblir standard. LLM/användare kan uttryckligen
välja approximativ geometri i MCP:

1. `resolve_inventory(rows=[...], allow_mold_references=true)` läser den
   lokala Rebrickable-katalogen. Endast okända Rebrickable-ID:n kan få
   status `resolved_approximate` via samma direkta M-regler som Coverage.
   Elementens samtliga kända design-ID:n beaktas konservativt, eftersom
   angiven färg är LDraw-kod och inte Rebrickable-färg-ID.
2. Vid komplett upplösning, använd `color_inventory` och
   `allow_mold_references` från svaret i `create_model`. Servern väljer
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
delraden. Andra verktyg som själva återskapar BOM från MPD kan visa
referens-ID:t i stället. Motorns BOM är auktoritativ för faktiskt lager.

## Verifiering

Den lokalt importerade CSV-katalogen gav tillgängliga referenser för
67688 -> 4488, 66897 -> 21445, 35336 -> 4176, 63783 -> 16968 och
42947 -> 18892. Tvetydiga 3660 förblir utan approximation.
Test med faktisk geometri: bygg en modell med 67688, anslut en
vanlig bricka och exportera original-ID separat från geometrin.
Automatiska tester verifierar opt-in, tvetydighet, misslyckad import,
separat lager, byte, undo, återläsning utan katalog, modellkopiering,
ägarisolering, bild och MCP-transport. Isolerad PostgreSQL verifieras
i GitHub CI.

Fysisk utbytbarhet eller fullständiga kopplingar garanteras inte.
Automatisk import av samtliga färgade delar från ett set ingår inte:
användaren/LLM anger käll-ID, antal och fysisk LDraw-färg som tidigare.
