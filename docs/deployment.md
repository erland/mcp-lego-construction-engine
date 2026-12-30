# Driftsättning och persistent lagring

## Privat MCP-pilot över HTTPS

HTTP-läget använder samma konstruktionsverktyg över Streamable HTTP. OAuth upptäcks via MCP-serverns metadata. Google autentiserar användaren, tjänsten kontrollerar verifierad e-post mot allowlistan och modeller kopplas till Googles stabila konto-ID. Åtkomstpolicy gäller för varje verktygsanrop.

Konfigurera en Google OAuth-klient av typen **Web application**. Lägg till den fullständiga adressen för tjänstens Google-callback, exempelvis `https://lego.example.org/oauth/google/callback`. ChatGPT:s egen callback har ett annat syfte och hämtas från MCP-anslutningens inställningar.

| Miljövariabel | Värde |
| --- | --- |
| `MCP_PUBLIC_ORIGIN` | Tjänstens externa HTTPS-origin, exempelvis `https://lego.example.org`. |
| `GOOGLE_CLIENT_ID` | Klient-ID:t från Google Cloud. |
| `GOOGLE_CLIENT_SECRET` | Hemligheten från Google Cloud. Sätt den i driftmiljöns hemlighetshantering. |
| `GOOGLE_ALLOWED_EMAILS` | Kommaseparerade Google-konton, som `person@example.org`. |
| `MCP_OAUTH_REDIRECT_URIS` | Sätt `https://chatgpt.com` för ChatGPTs dokumenterade OAuth-callbacks utan att känna till anslutningens callback-ID. Alternativt anger du exakta, kommaseparerade HTTPS-callbackadresser. |

Starta en instans bakom en HTTPS-proxy som bevarar den externa Host-headern. Servern lyssnar på loopback som standard. Använd `--host 0.0.0.0` endast om proxyn når servern via ett internt nät eller en container. Begränsa anropsfrekvensen för de publika OAuth-endpointsen i proxyn och håll OAuth-frågesträngar utanför åtkomstloggarna.

```bash
.venv/bin/python -m lego_engine.mcp_server --transport http --ldraw "$LDRAW_ROOT" \
  --cache /path/to/private/persistent/cache
```

Lägg till `https://lego.example.org/mcp` i MCP-klienten och använd dynamisk klientregistrering. Med PostgreSQL-konfiguration sparas registrerade klienter, access- och refresh-sessioner och modeller i databasen. Access- och refresh-token lagras endast som SHA-256-hashar. Klientmetadata inklusive eventuella klienthemligheter behöver kunna läsas av MCP SDK för klientautentisering, så skydda databasen och dess säkerhetskopior. Giltiga sessioner överlever omstart med samma tjänsteorigin och allowlista; access-token gäller högst en timme och refresh-sessionen högst sju dagar från inloggningen. Uppdatering av token är atomär och återkallelse beständig. Pågående Google-inloggningar och kortlivade engångskoder måste däremot göras om vid ett avbrott. Utan PostgreSQL används som tidigare SQLite för klientregistreringar och processminne för sessioner och modeller.

Det automatiska testet använder tjänstens faktiska OAuth- och MCP-endpoints samt en lokal nyckel som simulerar Googles ID-token. I en driftsatt miljö ska två tillåtna Google-konton kunna bygga och exportera egna modeller. En användare utanför allowlistan ska nekas inloggning och ett annat tillåtet konto ska nekas åtkomst till den första användarens modell.



## Persistent lagring (PostgreSQL)

Använd samma PostgreSQL-instans som Blender Workspace, men en **egen databas och roll**. Skapa databasen och rollen med ordinarie DBA-rutin; motorn skapar enbart sina egna tabeller i den redan skapade databasen. Sätt följande variabler i driftmiljön:

| Variabel | Exempel |
| --- | --- |
| `PGHOST` | Privat adress till PostgreSQL |
| `PGPORT` | `5432` (standard) |
| `PGUSER` | `lego_construction_engine_app` |
| `PGPASSWORD` | Rollens lösenord (hemlighet i Coolify) |
| `PGDATABASE` | `lego_construction_engine` |
| `PGSSLMODE` | Valfritt; enligt serverns TLS-konfiguration, t.ex. `verify-full` |

Coolify kräver `PGHOST`, `PGUSER`, `PGPASSWORD` och `PGDATABASE`. En separat engångstjänst `migrate` kör transaktionella, versionsregistrerade migreringar under PostgreSQL-lås innan `engine` får starta. Även motorn verifierar databaskonfigurationen vid start och kör migrationerna idempotent. Om databasen inte går att nå eller migrationen misslyckas startar inte MCP-servern. Utanför produktions-Compose kan alla PG-inställningar utelämnas för lokal testning i minnet; ofullständig konfiguration avvisas. PostgreSQL exponeras inte via Compose och lösenordet anges separat, inte i en URL. Behåll volymen för LDraw och cache. Vid första start med PostgreSQL importeras befintliga klientregistreringar från SQLite om filen finns (utan att skriva över tidigare importerade klienter). Befintliga processlokala sessioner kan inte flyttas automatiskt; första övergången kräver normalt ny inloggning.

Varje godkänd revision sparar hela modellens aktuella tillstånd (del-ID, instanser, färger, poser, kopplingar, ordning, inventory och delurval). Ändringar använder en atomär revisionskontroll i databasen. `list_models` visar egna modell-ID:n, revisioner och delantal med paginering. Motorn återställer sitt rumsindex från den sparade modellen vid behov; temporära placeringsförslag sparas inte och måste sökas om efter omstart. Inga gamla modeller i processminnet migreras automatiskt.

**Versionshistorik (schema 4):** migreringen skapar
`lego_model_revisions` med en fullständig snapshot per modell och
revision, inklusive nuvarande revision för befintliga modeller.
En databastrigger sparar varje ny revision atomärt med den aktuella
modellen och dess revisionskontroll. Även en redan startad äldre worker
som skriver efter migreringen omfattas. Misslyckade eller återkallade
transaktioner lämnar ingen historikrad. Historiken ägarfiltreras via
modelltabellen och raderas med modellen (foreign key, ON DELETE CASCADE).
Inga tidigare överskrivna revisioner återskapas.

Säkerhetskopiera före migreringen. Fulla snapshots kan växa kvadratiskt
med antalet steg i en växande modell; ingen automatisk gallring ingår.
Följ databasstorlek, backupstorlek och lagringskapacitet. En äldre image
som inte känner till schema 4 avvisar schemat vid start; planera
eventuell återgång med kompatibel version eller verifierad backup.

**Miniatyrbilder (schema 5):** tabellen `lego_thumbnails` sparar en bild per
modell, av den revision som senast visades i modellistan. Den ritas vid första
visningen och raderas med modellen. En äldre image som inte känner till schema 5
avvisar schemat vid start; tabellen och raden med version 5 i
`lego_schema_migrations` kan då tas bort utan att modeller går förlorade.

## Driftsätt en release i Coolify

Publicera en GitHub Release med exempelvis taggen `v0.1.0`. GitHub Actions bygger och testar Linux-imagen för amd64 och publicerar den som `ghcr.io/erland/mcp-lego-construction-engine:v0.1.0`. En förhandsrelease som `v0.1.0-rc.1` får sin egen tagg.

### Förbered den gemensamma PostgreSQL-instansen

Skapa en egen databas och roll på den PostgreSQL-instans som redan används av exempelvis Blender Workspace. Exempel i en administrativ `psql`-session:

```sql
CREATE ROLE lego_construction_engine_app LOGIN;
\password lego_construction_engine_app
CREATE DATABASE lego_construction_engine OWNER lego_construction_engine_app;
```

`\password` är ett psql-kommando som frågar efter lösenord interaktivt. Tillåt anslutning från Coolify-containrarna via privat nät och serverns autentiseringsregler. Använd aldrig Blender Workspaces databas eller roll för LEGO Construction Engine. Om PostgreSQL redan körs i Coolify behöver dess interna adress/nät vara åtkomlig från båda tjänsterna; använd samma värd och port som i Blender Workspace om det nätet är tillgängligt. Databasen ska inte exponeras publikt enbart för detta.

### Uppdatera eller skapa Coolify-applikationen

1. Använd en Docker Compose-applikation från repot med `/compose.yaml`. För en befintlig installation, behåll samma resurs och volym.
2. Sätt **`ENGINE_IMAGE`** till den nya versionsmärkta GHCR-imagen; samma image används för båda tjänsterna. Fyll i PG-inställningarna i tabellen ovan, behåll Google- och MCP-inställningarna. Lägg lösenord och klienthemlighet som maskerade miljövariabler i Coolify. `PGPORT` har standardvärdet 5432, `PGSSLMODE` standardvärdet prefer. Använd tjänstens korrekta TLS-konfiguration, t.ex. verify-full med betrodd CA där det stöds.
3. Koppla HTTPS-domänen **endast** till tjänsten **`engine`** på intern port **8000**. `migrate` har ingen domän, och ska avslutas med kod 0. Compose innehåller ingen PostgreSQL-container.
4. Driftsätt. Kontrollera att `migrate` loggar `Verified migrations: 1, 2, 3` och att `engine` startar. Om migrationen misslyckas, korrigera databasinställningar eller nätåtkomst innan ny deployment.
5. Vid övergång från processlokal OAuth krävs normalt ny inloggning en gång. Skapa en testmodell, kontrollera `list_models`, gör en omdeployment och kontrollera att modellen går att exportera med samma giltiga session.

Compose behåller den namngivna volymen `engine-data`. Vid första starten hämtar tjänsten det officiella LDraw-arkivet, verifierar SHA-256 för version 2026-12 och packar upp det i volymen. Efter det används de sparade filerna. Modeller och OAuth-sessioner ligger i PostgreSQL, inte i volymen. Säkerhetskopiera databasen före uppdatering och bevara samma databas, roll, tjänsteorigin och volym. Befintliga klientregistreringar importeras om den gamla SQLite-filen finns kvar; tidigare modeller som bara finns i minnet kan inte återställas av databasen. Kontrollera databasschemats kompatibilitet innan återgång till en äldre image; äldre versioner kan avvisa nyare migrationer.

CI kör ett lokalt PostgreSQL-test som separat container utanför produktions-Compose, verifierar obligatoriska databasuppgifter, blockerad start vid felaktig migration, samt samma OAuth-session och MPD efter omdeployment. Release-workflowet använder samma kontroll innan image publiceras.

Första starten hämtar arkivet från projektets egen kopia, en GitHub-release med taggen `ldraw-<version>`, och behöver därför nå `github.com`. LDraw ersätter sin egen fil vid varje ny version, så den går inte att låsa mot. Kopian är det oförändrade officiella arkivet med licensfilerna (CC BY 2.0 och 4.0, se `CAreadme.txt` i arkivet). Om du redan har det verifierade arkivet kan du förse containern med det som en skrivskyddad fil och sätta `LEGO_LDRAW_ARCHIVE` till sökvägen inne i containern. Docker Image-läget stöder även ett redan uppackat bibliotek monterat skrivskyddat på `/ldraw`.

### Byta LDraw-version

1. Hämta `complete.zip` från library.ldraw.org och räkna dess SHA-256.
2. Skapa en release med taggen `ldraw-<version>` och arkivet som bilaga, inte markerad som senaste. Releaser vars tagg inte börjar på `v` bygger ingen image.
3. Ändra `RELEASE` och `CHECKSUM` i `lego_engine/ldraw_install.py`, samt adressen och kontrollsumman i `scripts/fetch-test-ldraw.sh`.
4. Uppdatera registret med `scripts/catalog-connectors.py update --mount` och gå igenom borttagna och misslyckade fästen.
