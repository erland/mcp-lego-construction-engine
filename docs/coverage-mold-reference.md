# Approximativa gjutformsreferenser i Coverage

Rebrickables lokalt importerade `part_relationships.csv` innehåller
gjutformsrelationer av typen `M`. En direkt relation, i båda riktningarna,
kan ge en approximativ geometrireferens om originalets LDraw-geometri
saknas och den exakta identiteten är okänd eller referensen saknas.

Kandidaten måste ha samma Rebrickable-kategori, källbelagd LDraw-identitet
(explicit extern identifierare eller korroborerat delnummer och namn),
komplett tillgänglig geometri och stödda kopplingar. Om flera olika
tillgängliga geometrier återstår väljs ingen. Ingen transitiv sökning eller
ersättning av en befintlig exakt LDraw-geometri sker. Tvetydiga exakta
identiteter ändras inte. Kända mekaniska brister hos referensen kvarstår.

`approximate_mold` grupperas som `approximate` och ingår bland bitar att
undersöka. En separat summering visar sannolikt eller approximativt
stöd. Originalets identifierare, relation, vald geometri och
referensstatus finns kvar i rapporten och exponeras via webb/MCP/export.
Ingen API-hämtning eller individuell delregel krävs.

## Lokal kontroll med importerade CSV-filer och låst LDraw-katalog

| Set | Antal | Sannolikt stöd | Approximativt stöd | Summa |
|---|---:|---:|---:|---:|
| 60320 | 540 | 479 | 8 | 487 |
| 41741 | 300 | 275 | 3 | 278 |

60383, 60312 och 31088 var oförändrade. Exempel: 67688 -> 4488
(fyra delar i 60320), 66897 -> 21445 (en del), 35336 -> 4176
(en del vardera i 60320 och 41741). Det är undersökningskandidater,
inte verifierat identiska eller fysiskt utbytbara delar.

## Avgränsning

Detta steg gäller rapportering för setanalys. Exakt inventarieupplösning,
modellskapande, placering och BOM är oförändrade. Nästa steg är ett
valbart byggläge som bibehåller den verkliga delidentiteten och kvantiteten
separat från den ungefärliga geometrin. Gjutformsrelationen i sig bevisar
varken geometrisk likhet, kopplingspositioner eller fysisk passning.
