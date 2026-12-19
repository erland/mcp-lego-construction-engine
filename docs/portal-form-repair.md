# REPAIR-PORTAL-FORM-ORIGIN

Driftobservation: POST av set 60383 på /coverage gav "Invalid request".
Den texten returneras innan jobbet startas när read_form avvisar
begäran. En konkret konflikt är att webbportalens HTML-svar tidigare
ärvde Referrer-Policy: no-referrer. Fetch-standarden §3.2 anger att
icke-CORS POST med den policyn serialiserar Origin som null; read_form
avvisar korrekt null. Den faktiska requestheadern på användarens
server har inte insamlats.

Rättning: portalens svar använder same-origin, inte OAuth:s no-referrer.
Formulärens ursprung bevaras vid samma origin och referrer skickas inte
till annan origin. CSRF, autentisering, storleksgränser och explicit
originvalidering är oförändrade. Ett avvisat Coverage-formulär visar
ett begripligt fel med länk till en ny analys istället för en tom sida.

Verifiering:
- 6 HTTP/auth-tester godkända (3 PG-varianter lokalt hoppade över).
- Test av HTML-header, korrekt origin och formulär för 60383 med
  tomma valfria fält; null/extern origin och fel CSRF avvisas.
- Faktisk lokal HTTP med användarens SQLite-katalog och formdata för
  60383-1: redirect till analysjobbet, komplett rapport med 95 delar.
- Browserbinären saknades i lokal miljö; faktisk native-browser-
  verifiering och driftsatt miljö återstår. HTTP-testerna använder
  explicita browser-lika Origin-/Referer-headers.
- Ingen ny Compose-konfiguration eller nya beroenden.

Referens: https://fetch.spec.whatwg.org/#append-a-request-origin-header
