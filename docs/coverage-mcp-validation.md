# DEV-066 – MCP Coverage

## Implementering

Två verktyg exponerar samma CoverageJobs, analysprocess och autentiserade
ägarskap som portalen. Stdio använder den lokala processens ägare. MCP
startar inga modeller, skriver inte till katalogen och anropar inte Rebrickable.
Samma validering av inventarium och förväntningar används som portalen.

Resultatet hämtas asynkront med summary, categories eller parts. Parts
är källrader (inte kanoniska grupper); ett Rebrickable-filter omfattar
endast den berörda källraden. Summeringarna är oförändrade från Coverage,
medan MCP:s kompakta vy utelämnar fullständiga familjeaggregat och
källmetadata som finns i portalens JSON-export/CLI. Sidgräns 50 rader
och cirka 32 KiB kompakt JSON; större enskild evidens markeras uttryckligen.
Ägarskap, concurrency, TTL och rapportgränser följer DEV-065.

## Lokal verifiering

- test_coverage_mcp.py: 3 godkända (stdio med syntetisk importerad
  setkatalog, källkategori, exakta okända käll-ID:n, sidstorlek och bytegräns).
- test_auth.py: 6 godkända, 3 PostgreSQL-test hoppade över lokalt.
  Inkluderar verklig HTTP-tool call med simulerad Google-inloggning,
  ägarisolering mellan två konton och samma rapports JSON-export i portalen.
- test_coverage_portal.py (5), test_coverage.py (4),
  test_set_inventory.py (10), test_part_identity.py (3): alla godkända.
- Faktiska användarlevererade CSV-filer, lokalt importerad SQLite-snapshot:
  analys via faktisk stdio MCP av 60383-1 gav 95 fysiska delar (52 grupperade
  deltyper): 79 med detekterade kopplingar, 4 tvetydiga, 6 okända, 6 i
  ostödda kategorier. MCP:s filtrerade källrader summerar till respektive
  statusantal. Exempel: 3665 (4, tvetydig), 25269 (2, okänd),
  11303 (1, ostödd kategori). Detta är inte full mekanisk verifiering.

Ingen ny CI-körningstyp, nya beroenden eller ändrade mekaniska regler.
Befintlig PR-CI kör hela testsamlingen och PostgreSQL-verifiering.
Full katalogbaseline och prioritering hör till DEV-067.
Driftsatt MCP-koppling har ännu inte verifierats.
