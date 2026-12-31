# Design: testkör en modells rörelser

Byggt: steg 1 (`motion.py`, `motion_solver.py`), steg 2 (**Testkör** i
portalen, `web_drive.py`) och steg 3 (utväxling). Steg 4 är förslag. Bygger vidare på [generell ledmodell](joint-model-design.md).

I steg 1 räknas en led i en del (vridbara tvådelars delar och universalknutar)
som stel, och en axel i en stötdämpares korshål vrids inte med dämparen.

## Mål

På modellens sida kan man vrida en ratt eller ett hjul, eller skjuta en
kuggstång, och se allt som hänger ihop röra sig. Modellen ändras inte: ingen
ny revision, inget att ångra.

## I dag

- `swing_parts` vrider eller skjuter kring en led och sparar resultatet.
- Länkar räknas bara om de har två kulskålar, och bara vid glidning, en okänd
  vinkel per länk. Ett parallellstag av en balk på två pinnar räknas inte.
- Drivkedjan säger vad som vrids tillsammans, inte hur fort eller åt vilket håll.

## Kroppar och leder

En **kropp** är delar som inte kan röra sig mot varandra. En **led** är det som
finns kvar mellan två kroppar. Båda härleds ur modellens kontakter.

| Kontakt | Frihet mellan delarna |
| --- | --- |
| Knopp i rör, axel i korshål, axelskarv | ingen |
| Pinne eller axel i runt hål, klämma på stång, gångjärn, vridskiva | vridning kring linjen |
| Kula i skål | tre vridningar |
| Universalknut, CV-knut | två vridningar, som för vidare varvet |
| Angiven glidled | förskjutning längs linjen, inom gränser |
| Stötdämpare | avståndet mellan ögonen, inom slaget |

Två pinnar mellan samma delar låser dem utan särskild regel, eftersom båda
villkoren ska gälla. Axlar i runda hål hålls kvar längs linjen.

Två tillägg gör att modellen inte glider isär eller frågar om en led som inte
kan röra sig. Två kroppar som hålls av leder på olika linjer, direkt eller genom
pinnar, räknas som en kropp. En axelände som når minst 10 LDU in i ett runt hål
räknas som ett lager, även om det är för kort för att hålen ska räknas som
fylld vid byggandet.

Det som inget tvingar står kvar. En led på en friktionspinne tar emot tio gånger
mer än en slät, och en stötdämpare behåller sin längd tills något trycker på den.
Annars fördelar lösaren en fri rörelse på måfå, så att till exempel fjädringen
slår i botten när man vrider ett hjul.

**Länk är ingen deltyp.** Varje kropp med leder till två andra fungerar som
länk: balk, kullänk, böjd arm eller en hel hjulhållare. Det som byggs ut när
något saknas är tabellen ovan, inte en lista över länkar.

## Lösare

En **drivande led** får ett värde. Lösaren söker lägen för alla andra kroppar så
att varje leds villkor håller:

- Värdet stegas från nuläget i små steg, så att lösningen följer samma gren och
  inte hoppar till spegelläget.
- Varje steg löses numeriskt (dämpad minsta kvadrat, `numpy`). Den minsta
  rörelsen väljs när något hänger fritt.
- Går villkoren inte att uppfylla stannar rörelsen vid sista giltiga steget,
  med den led som tar emot.
- Krockar mellan kroppar kontrolleras i varje steg. Det säger inget om vägen
  mellan stegen.

Utväxling är ett villkor mellan två vinklar (kuggantal och riktning), eller
mellan en vinkel och en förskjutning (drev och kuggstång).

Vilka hjul som går i ingrepp avgörs av `gear_mesh.py`, samma regler som vid
montering. Villkoret säger att tänderna går lika långt i kontaktpunkten, så
raka drev, vinkeldrev, knopphjul, snäcka, kuggstång och differentialens koniska
drev följer samma regel. Snäckan räknas som högergängad, som i LDraw. Två hjul
som fortfarande är i ingrepp krockkontrolleras inte mot varandra, eftersom
motorns solida modell inte kan fläta kuggarna i alla lägen. En inskjuten
drivring låser kopplingshjulet mot axeln.

## Modellsidan

**Testkör** bredvid 3D-visningen:

1. Välj vad som står still. Det som redan är angivet med `set_mechanism` är
   förvalt.
2. Klicka på det som ska drivas, till exempel ratten. Kan delen
   vridas på flera olika sätt ritas axlarna över modellen och man väljer en.
   Axlar som sitter fast erbjuds inte, och axlar som ger samma rörelse räknas som
   en. Utöver delens egna leder erbjuds en led mot det fasta längre bort om den
   flyttar själva delen, till exempel fjädringen från ett hjul.
3. Något som vrids spelas upp eller stegas, så många varv man vill. En glidled
   dras med ett reglage. Det som tar emot visas.

En del med hål på en axel kan dessutom skjutas längs axeln, utan att något är
angivet (`axle_slide.py`). Det som sitter i delen följer med. Valet ritas som en
dubbelpil bredvid axeln och erbjuds bara när det finns minst en halv stud att gå,
och inte när det som följer med når axeln igen, en del som står still eller en
stötdämpare. Rörelsen tar stopp när något tar i eller delen lämnar axeln. Länkar
som hänger mellan delen och resten räknas inte om, så en sådan del erbjuds inte.

Valen gäller bara besöket och sparas inte i modellen.

Servern svarar först med 30° åt varje håll (för en glidled hela slaget) och
därefter 45° åt gången, med delarnas lägen per steg. Sidan hämtar i förväg,
spelar inte fortare än nästa del hinner räknas ut och visar ”Räknar vidare…” över
modellen om den ändå hinner ikapp. Varje svar talar om var kropparna står, och nästa anrop
fortsätter därifrån. Krockar söks i vart tredje steg och i de mellanliggande
först när något tar i, så en beröring kortare än så kan missas. Anropet är läsande, kräver samma
inloggning och ägarskap som modellsidan och har tak för antal delar och steg.
Sidans 3D-visning måste rita delarna var för sig, som byggsidan gör.

Bygg- och redigeringsläget ändras inte.

## Steg

| Steg | Innehåll | Går att prova |
| --- | --- | --- |
| 1 | Kroppar, leder och lösare för vridning, kula, glidled och stötdämpare | tester: fyrledsstag, kullänkar, fjädring med två armar |
| 2 | Testkör på modellsidan | styrning med parallellstag och ratt med vev |
| 3 | Utväxling: axlar, kugghjul, hjul, drev och kuggstång | ratt via kuggstång, växellåda i ett läge |
| 4 | Universalknut, CV-knut och differential | drivlina till styrande hjul |

Varje steg är en egen PR. Den befintliga länkberäkningen (`linkage.py`) står
kvar. Om den ska ersättas av lösaren avgörs efter steg 2.

## Avgränsningar

- Geometri, inte krafter: ingen tyngd, friktion, glapp eller böjning.
- Differentialen antar att den ena utgående axeln står eller att båda går lika.
- Drivringen står i det läge den har i modellen.
- Mekanismer där samma indata ger flera lägen (dödpunkter) kan stanna.
- MCP får inget nytt verktyg i de här stegen.

## Risker

- Vilka kontakter som ger frihet måste stämma med motorns verkliga kopplingar.
  En som saknas i tabellen behandlas som stel och visas som att det tar emot.
- Stora modeller: lösaren måste hålla sig till de kroppar som faktiskt kan röra
  sig, och krockkontrollen till närliggande delar.
