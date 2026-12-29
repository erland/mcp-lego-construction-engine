# Design: generell ledmodell

Förslag. Steg 1 (fast del), 2 (glidled) och 3 (länkar följer) är byggda, universalknuten
inte. Steg 3 gäller tills vidare när en glidled driver, inte en vridning. Steg 4
(stötdämpare, endast 6,5L) är också byggt: dämparen har ett eget fält
(`compression`) i stället för `joint_offset`. Dagens beteende beskrivs i
[modellredigering](model-editing.md).

## Varför

Kopplingarna var för sig räcker för att bygga en styrning, men inte för att röra
den. Ett provbygge (kuggstång, två styrlänkar, två hjulhållare på en balk)
visade:

- Motorn vet inte vilken del som står still. Vrids en hjulhållare i den färdiga
  styrningen följer balken med, eftersom den hänger ihop med hållaren via andra
  sidans länk.
- Bara vridning finns. Kuggstången ska glida.
- En länk följer inte med när det den sitter på flyttas. Alla lägen fick räknas
  ut för hand.

Stötdämparna (76537, 89953) behöver också glidning, och universalknuten 61903
två vridningar kring olika axlar.

## Begrepp

| Begrepp | Betydelse | Sparas |
| --- | --- | --- |
| Fast del | står alltid still | ja, per modell |
| Vridled | en frihet kring en linje | nej, härleds ur kontakterna som i dag |
| Glidled | en frihet längs en linje, med gränser | ja, anges av användaren |
| Länk | del med två kulskålar, eller två kulor, mellan två kulor | nej, känns igen på kopplingarna |

En del kan placeras löst (`build_step` med `loose`), så att en kuggstång utan
fäste kan läggas i en färdig ram.

Glidleden måste anges, eftersom den inte går att läsa ur kontakterna:
kuggstången i provbygget har inget fäste som styr den. Gränserna anges av samma
skäl. Motorn gissar inget slag.

En länk räknas inte som en kropp som ska lösas. Den är ett villkor: avståndet
mellan de två kulorna är konstant. Länkens läge räknas sedan fram ur kulornas
(`ball_links.py` gör det redan).

## Lösning

En rörelse har en **drivande** led, där användaren anger värdet.

1. Flytta det som sitter på den drivna delen, utan att gå igenom länkar eller
   fasta delar.
2. För varje länk vars ena kula flyttades: finn vridningen på andra sidan som
   återställer avståndet. Med en okänd led per länk finns en exakt formel
   (`swing.solve`). Välj den lösning som ligger närmast nuvarande läge.
3. Flytta det som sitter på den sidan, och lägg länken mellan de nya lägena.
4. Kontrollera hela slutläget med `edit_validation.evaluate_edits`, som i dag.
   Allt godtas eller inget.

Saknas lösning nekas rörelsen, och svaret säger vilken länk som inte räcker och
hur långt den drivande leden kan gå. Provbygget behöver bara en okänd per länk.

## MCP-kontrakt

Befintliga verktyg och svar ändras inte för modeller utan fast del och glidled.

- `set_mechanism(model_id, expected_revision, fixed=[instance_id],
  sliders=[{instance_id, axis_ldraw, min_ldu, max_ldu}])` ersätter modellens
  deklaration. Den sparas i ögonblicksbilden och ändras med ett nytt anrop, inte
  med `undo`.
- `swing_parts` får `slide_ldu` som alternativ till `rotate_deg`, för en del med
  glidled. Då utelämnas `on_instance_id`.
- Svaret listar `carried_instance_ids` som i dag, plus `solved` med de leder som
  räknats fram och deras värden.

## Uppdelning i PR:er

| Steg | Innehåll | Klart när |
| --- | --- | --- |
| 1. Fast del | `set_mechanism` med `fixed`; `swing_parts` flyttar aldrig en fast del utan svarar `fixed_part_would_move` | balken i provbygget inte kan följa med; gamla modeller och tester oförändrade |
| 2. Glidled | `sliders` och `slide_ldu`, utan länkar | kuggstången glider med sina kulor, stoppar vid gräns och kollision |
| 3. Länkar följer | punkt 2–3 under Lösning | styrningen styr med ett anrop, ±10 LDU, och länkarna har kontakt i båda ändar |
| 4. Stötdämpare | hopmonterad del med glidläge, sparat som `joint_offset` vid sidan av `joint_angle` | dämparen kan tryckas ihop, och en upphängning med en länkarm följer |
| 5. Universalknut | två vridningar i en del | en vinklad drivaxel går att bygga |

Gemensam kod för ledtyper bryts ut i steg 2, när det finns två typer att samla.
Varje steg har positiva och negativa tester samt ett test på MCP-nivå.

Kontrollera före steg 4 och 5 hur 76537 och 61903 kan delas. LDraw ritar båda
som sammansättningar av tre delar (stötdämparen med fjäder), och dagens
`joints.py` klarar bara två.

## Utanför omfånget

- Flera okända leder som måste lösas samtidigt, till exempel fjädring med övre
  och undre länkarm. Det kräver en numerisk lösare och tas när ett bygge
  behöver det.
- Kollision under rörelsen. Bara slutläget kontrolleras.
- Kuggdriven rörelse, så att ett varv på ratten flyttar kuggstången.
- Portalen. Byggsidan får den fasta delen respekterad, men inget eget
  gränssnitt för glidning.
- Böjliga axlar och slangar.

## Vägval att ta ställning till

| Fråga | Förslag | Alternativ |
| --- | --- | --- |
| Hur väljs den fasta delen? | anges uttryckligen; utan den gäller dagens beteende | första byggda delen är fast, vilket ändrar beteendet för befintliga modeller |
| Glidled | anges för hand med gränser | härledas för kända delar, med en lista att underhålla |
| Portalen | senare | med i steg 3 |
