# DEV-065 – Coverage i webbportalen

## Omfattning och beslut

DEV-064 slutfördes med godkänd PR-CI för commit
`9dd5b7583042e680d8666d4214025b860d46b206`, körning 50482146977,
mergad som `aea4532aa1b61676e009602028614fba01037c61` med godkänd main-CI
50483185807.

Coverage-portalen återanvänder `analyze_coverage` och
`analyze_set_coverage`; mekanik, identitetsmappning och rapportkontrakt
ändras inte. Analys från set, explicit inventarium och hela kanoniska
LDraw-katalogen. Källbelagda förväntningar kan anges för att redovisa delvis
stöd. Kategorier/status, paginerade detaljer och fullständig JSON respektive
filtrerad CSV. Grupp kan innehålla flera käll-ID:n; kategorifilter matchar
grupp om minst ett käll-ID har kategorin. Ingen modellmutation.

Servern kör analysen separat i en subprocess med egen temporär cache,
lägre processprioritet där möjligt och deadline 30 minuter. En aktiv
analys per serverprocess, max tre senaste rapporter, 32 MiB per rapport,
en timmes livslängd. Rapporter är processlokala och försvinner vid omstart.
Privat portalkonto krävs; POST använder befintlig CSRF/origin-kontroll.
Ägarskap kontrolleras för alla rapport- och exportanrop. Formulär är
begränsade till 64 KiB, explicit inventarium max 256 rader/1 miljon delar.
CSV neutraliserar inledande formeltecken. Ingen ny databas eller tjänst.

## Lokal verifiering

- Fokuserade tester för jobbgräns, ägarskap, TTL, indata, filter, HTML-
  escaping och CSV, en faktisk separat analysprocess för syntetisk
  setinventering och en begränsad faktisk LDraw-katalog.
- HTTP-test med faktisk separat analysprocess: autentisering, CSRF/origin,
  validering, status, rapport, filtrerad CSV, JSON, ägarisolering.
- Verkligt set 60383-1 från användarens importerade CSV-katalog: 95 delar,
  79 med detekterade kopplingar, 6 otillåtna kategorier, 4 tvetydiga,
  6 okända. Rapporten innehåller Rebrickable-kategorier och renderades
  till HTML utan att förändra analysresultat.
- Fullständig kataloggenomgång ingår inte i lokal/CI-verifiering; den
  planeras för DEV-067. Befintliga PostgreSQL-tester överlåts åt CI.
- Lokalt PASS: 5 Coverage-portaltester, 6 körbara HTTP/autentiseringstester,
  4 Coverage-, 3 identitets- och 10 setinventeringstester (28 totalt).
  3 PostgreSQL-specifika HTTP-tester hoppades över lokalt.
- Inga externa katalogfiler checkas in och inga nya CI-jobb behövs.

