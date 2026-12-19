# REPAIR-REBRICKABLE-IMPORT

## Driftfel

Samtliga tolv CDN-anrop returnerade HTTP 200, men importen avbröts
med en saknad parent i inventory_minifigs.inventory_id. Compose hade redan
en persistent volym och korrekt katalogväg. Den nedladdade omgången fanns
tidigare endast i en temporär katalog och försvann vid importfel.

## Rättning

En komplett nedladdning sparas som en atomiskt utpekad omgång innan import.
Automatisk init återanvänder sparade filer om SQLite saknas. Manuell
omimport via portal eller --cached gör inga nätanrop. En avbruten
nedladdning ersätter inte senaste kompletta omgången. En ny komplett
omgång ersätter den gamla råfilslänken; SQLite byts separat efter
framgångsrik import.

Importen fortsätter vid felaktiga enskilda rader, constraints och
validerade saknade referenser. Manifest och portal visar antal förkastade
rader per tabell; loggen visar feltyper. Enskilda berörda inventory-ID:n
eller setnummer sparas för att avvisa en ofullständig specifik inventering
utan att blockera övriga set. Oidentifierbara fel har en global varning.
Fil-/schemafel eller helt oanvändbara kärntabeller stoppar importen;
en tidigare databas bevaras. Schema v2 läses tillsammans med v1.
Gamla v1-snapshots behöver inte laddas ned på nytt.

## Verifiering

- 13 katalog- och inventarietester godkända, inklusive återanvändning efter
  importfel, utebliven nätåtkomst vid omimport, constraint-fallback,
  isolerad orfanrad, berört inventarium och v1-läsning.
- 6 HTTP/auth-tester godkända (3 PostgreSQL-tester lokalt hoppade över).
  Ny omimportknapp följer samma autentisering och CSRF som katalogrefresh.
- 3 MCP-, 5 portal- och 4 Coverage-tester godkända.
- Faktiska användarlevererade CSV: 1 922 222 rader importerade utan bortfall.
  En artificiell extra orphanrad (inventory_minifigs.inventory_id)
  resulterade i 1 922 223 källrader, 1 922 222 importerade, en förkastad.
  Oförändrade antal i 60383 (95), 31088 (230), 60312 (94).
  Detta reproducerar relationstypen, inte den specifika live-CDN-snapshoten
  som misslyckades på användarens server.
- CI och användarens faktiska deployment återstår.

Ingen ny Compose-variabel, nya beroenden eller CI-körningstyp.
