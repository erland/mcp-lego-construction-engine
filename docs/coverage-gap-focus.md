# CHANGE-COVERAGE-GAP-FOCUS

Befintliga mekaniska råstatusar bevaras. En gemensam, deterministisk
stödklassificering sammanför connections_detected till likely_supported,
partial till partial, no_supported_connections och unsupported_category
till unsupported, samt identitets- och geometrifel till unknown.
Sannolikt stöd betyder endast att minst en stödd familj är detekterad
utan känd brist. Ingen ny mekanisk verifiering görs. Utan oberoende
förväntningar kan ytterligare brister finnas även bland sannolikt stödda.
Okänd identitet betyder inte mekaniskt saknat stöd.

Täckningsandelar och gapantal redovisas per fysiskt antal och grupperad
deltyp i rapport, webb och MCP. Angivna katalogantal ersätter inte
den faktiska analyserade kvantiteten. Rebrickable-kategorier räknar
källtyper separat. Kategorier sorteras efter gapdeltyper och kvantitet.
Brister prioriteras partial, unsupported, unknown, därefter antal,
kategori och ID. Rebrickable-kategorifilter begränsar källrader, även i
grupper med flera käll-ID:n.

Webb: bristlista först, alla bitar och filter tillgängliga; CSV följer
filtret och JSON behåller alla delar. Lokal förhandsvisning på begäran
av identifierad del i egen rapport; ingen extern bildhämtning eller
automatisk rendering av alla rader. Okänd geometri kan inte förhandsvisas;
Rebrickable-ID länkas till källan. MCP: samma summering, upp till fem
gapkategorier och fem källrader som preview; paginerad gaps och parts,
råstatus/support/kategorifilter, bibehållna svarsstorleks- och ägargränser.

## Verifiering

- 4 Coverage-, 6 portal-, 3 MCP- och 13 CSV-/inventarietester godkända.
- 6 HTTP/auth-tester godkända, 3 PostgreSQL-varianter lokalt hoppade över.
  Testar att standardvy och CSV utelämnar sannolikt stödda, all-vy tar
  med dem, lokal PNG fungerar samt annan ägare nekas.
- Faktiska användar-CSV (lokal snapshot), 60383-1: 95 delar och 52
  grupperade typer; sannolikt 79/95 (83,16 %) och 41/52 (78,85 %);
  saknat stöd 6 delar, okänt 10, delvis belagt 0. Webb och MCP
  överens om 11 grupperade bristdeltyper och 16 delar.
- Ingen live-deployment verifierad. Full CI inväntas.
- Nästa steg: generella källgrundade förväntningar för att bättre
  detektera delvis stöd, före bred baseline DEV-067.
