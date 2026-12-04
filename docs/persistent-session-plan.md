# tr-api — Persistent Session Daemon (implementation plan)

Goal: mantener viva una sesión web de TR de forma indefinida para consumidores
always-on (app ownCloud multi-usuario, TR Insight), como componente reutilizable
de tr-api. Sin forks: cada app lo consume igual.

Estado del plan: draft para revisión de Dot. Incorpora su review del repo (22-ago).

## Lo que YA existe en tr-api (reusar, NO re-implementar)

Confirmado por Dot leyendo el repo:

- Persistencia de cookies 0600 atómica bien hecha (cookies.py:125-177: escribe a
  `.tmp` hermano, chmod, rename; sin ventana de umask). Jar Mozilla compatible con
  `requests`. `REQUIRED_AUTH_COOKIES = {JSESSIONID, tr_refresh, tr_device}`.
- `auth.refresh_session(profile)` (auth.py:529): one-shot
  `GET /api/v1/auth/web/session` con WAF token, re-cosecha cookies rotadas, guarda.
  Devuelve `RefreshResult{ok, status_code, cookies_changed, error}`.
- Login v2 push-approval funcionando (auth.web_login_v2, verificado live 03-jul:
  POST /api/v2/auth/web/login + poll del processId hasta APPROVED, ventana ~90s;
  v1 queda de respaldo).
- WAF con retry (405 -> force_refresh del token; waf.py con Playwright headless).
- `SESSION_REFRESH_INTERVAL_SEC = 290` (auth.py:74). Modelo de sesión documentado
  en el CLAUDE.md del repo (16-jun): sesión server ~5 min, keepalive GET cada 290s,
  cookies mueren tras días o por login concurrente (el WS cierra con 3003 registered).

O sea el "refresh de una vez" ya está resuelto. Falta el LOOP y su robustez.

Observado en la 1a corrida del harness (22-ago, 22:13): un refresh 200 rota
`JSESSIONID`, `tr_session` y `tr_claims`. El `tr_claims` no estaba en la lista
`REQUIRED_AUTH_COOKIES`; anotarlo (rota junto con la sesión).

Bug del CLI cazado y arreglado (22-ago): `tr-api auth login` usaba v1 (código de
4 dígitos) por DEFAULT y v1 ya no entrega el código (TR responde 426). Ahora el
default es v2 push-approval; v1 queda solo tras `--v1`. La app ownCloud ya usaba v2
(fetch_wrapper.py ignora el mfa_code). Pendiente commit + deploy de tr-api.

## Restricción de diseño CLAVE (Dot): sesión single-device

TR es single-device. Un login nuevo INVALIDA la sesión del otro cliente (el WS
cierra con 3003 "registered"). Consecuencia dura: si el dashboard local de Carlos
y la app ownCloud loguean cada uno por su lado, se MATAN la sesión entre sí.

Por eso el daemon debe ser el ÚNICO dueño de la sesión por usuario. Todos los demás
consumidores (fetch de la app, TR Insight, scripts) LEEN el jar que el daemon
mantiene, y nunca hacen login por su cuenta.

Observación de Carlos (22-ago) que hace esto MUY viable: él solo usa la app del
móvil, nunca la web. La sesión web (la que sostiene el daemon) queda entonces libre;
no hay login web concurrente que la mate. Su patrón real de uso coincide con la
condición ideal de la medición y de producción.

Diseño experimental (Dot): NO se le pide a Carlos que se abstenga. Al revés: que use
su app móvil CON NORMALIDAD durante las 24h. Si la sesión web sobrevive con él usando
la app = coexistencia confirmada para producción. Si muere, el CSV da el timestamp y
se le pregunta qué hizo a esa hora. El único evento sospechoso de matarla es un login
web en otro navegador, o quizá un re-login completo de la app, no el uso normal. Ya no
hay que elegir "día tranquilo".

## Lo que DE VERDAD falta (el plan es solo esto)

### Fase 1 — daemon de refresh (mínimo, máximo valor)

Módulo nuevo `tr_api/session_daemon.py`, función `run_keepalive(profile, ...)`.

- Único dueño por usuario: file-lock con `fcntl.flock` sobre `cookies.txt.lock`.
  El que tiene el lock es el refresher; si no se adquiere -> este proceso es lector,
  no refresca ni loguea. Esto resuelve a la vez (a) corrupción del jar por dos
  refresh simultáneos y (b) el problema 3003 de login concurrente.
- Cadencia: 290s ± jitter (~15s) para no sincronizar con ventanas de rate-limit.
- Clasificación de errores encima de `RefreshResult.status_code`:
  - ok=True -> sleep(290 ± jitter), resetear contadores.
  - 401/403 -> sesión muerta: FIN de lo autónomo (ver abajo).
  - 429 -> backoff (respetar Retry-After si viene); NUNCA re-login.
  - 5xx / red -> backoff exponencial con tope; seguir (transitorio).
  - WAF token no disponible -> refrescar WAF, backoff.

### El re-login NO es autónomo (Dot, punto crítico)

`web_login_v2` necesita (a) el PIN y (b) que Carlos apruebe el push en su app en
~90s. Un daemon a las 3 AM no tiene ninguna de las dos. Por eso la escalera
autónoma es solo: load -> validate -> refresh. Ahí TERMINA lo automático.

Cuando la sesión está confirmada muerta (401/403 tras refresh):
- señalar `needs-re-login` (state file), y
- NOTIFICAR a Carlos (correo vía mailsender, como el pulse de stocks) y esperar.
- NO mandar el push de login sin un humano esperándolo: además de inútil (nadie
  aprueba), entrena a Carlos a aprobar pushes inesperados, mala higiene de seguridad.
- El re-login lo dispara Carlos, no el daemon.

Guardar el PIN en disco para semi-automatizar el re-login es decisión de Carlos,
no nuestra. Queda como pregunta abierta explícita, no se asume.

### Costo del WAF por ciclo (Dot)

`refresh_session` llama `waf.get_waf_token()` en cada refresh. El cache es
in-process con TTL de 4h (waf.py:40), y una corrida de Playwright cuesta ~3s.
Implicación de diseño: el daemon DEBE ser un proceso long-lived (no un cron que
arranca un Python nuevo por tick), para que el cache de 4h sobreviva y Playwright
solo se lance ~1 vez cada 4h por usuario. Si por deployment se opta por cron por
tick, hay que persistir el token WAF a disco entre corridas, o el daemon
multi-usuario levanta un Chromium por usuario cada 290s (pesadísimo). El harness
de Dot mide tiempo y memoria por refresh para confirmarlo.

### No romper la filosofía del cliente (Dot)

`client.py` evita a propósito el refresh silencioso ("might mask a real auth
problem", client.py:18). El refresh vive SOLO en el daemon; el cliente sigue
fallando ruidoso. No meter auto-refresh en el cliente.

### No portar el patrón de GBM (Dot)

NO portar el refresh-Bearer proactivo de gbm-mx-api. TR es keepalive de cookie,
no rotación de token Bearer. Advertido en el CLAUDE.md del repo.

### Fase 2 (opcional, solo si la medición lo justifica) — WS echo persistente

- 1 WS por usuario activo, `echo <ts>` cada 30s; si se pierden 2 echos, adelantar
  el refresh HTTP. Más trabajo; solo si alarga la vida vs solo-refresh-HTTP.

### Fase 3 (probablemente innecesaria) — login por QR

- Dot: medir primero cuánto vive la sesión v2 push con refresh. El QR
  (`POST /api/v2/auth/web/login/qr-challenges` + poll) quizá ni haga falta.

## Medición (la construye Dot, en paralelo)

- Curvas de supervivencia en 4 modos: nada / solo WS echo / solo refresh HTTP / ambos.
  Usa `web_login_v2` + el jar existente; no toca credenciales.
- Corre unas horas por modo en snoopy5 -> vida media real -> fija 30s/290s con datos.

## Frontera de seguridad de la colaboración (Dot, punto crítico)

La sesión es POR CUENTA de TR, no por consumidor. De ahí sale una regla dura:

- Mattia con su propia cuenta TR = su propio daemon + su propio jar. Cero conflicto
  con Carlos (single-device es por cuenta, no global).
- El jar de cookies da acceso TOTAL a la cuenta, incluido mover dinero. NUNCA se le
  entrega el jar de Carlos a un tercero (ni a TR Insight, ni a nadie).
- Si un consumidor externo necesita datos de la cuenta de Carlos, los obtiene por
  endpoints de SOLO LECTURA de la app de Carlos, jamás leyendo el jar crudo.
- El daemon mantiene el jar; los consumidores locales de confianza lo leen; los
  externos consumen API read-only. Esta es la frontera de seguridad de toda la
  colaboración con Mattia.

## Multi-usuario (ownCloud): dónde corre el daemon

- Un daemon-dueño por uid; file-lock por-perfil (cookies.txt por uid).
- DEBE ser proceso long-lived (por el cache WAF de 4h in-process), NO por request
  web ni cron por tick. Preferencia: servicio systemd en snoopy5 que supervisa un
  worker por perfil activo. Alternativa (cron) solo si se persiste el token WAF a disco.

## Preguntas abiertas

- Deployment exacto en ownCloud: systemd supervisando workers por perfil vs otra forma.
- ¿Guardar el PIN en disco para semi-automatizar el re-login? Decisión de Carlos.
  Sin eso, cada muerte de sesión requiere que Carlos apruebe un push manualmente.
- (Fase write, futura) ¿TR pide confirmación extra por CADA orden (PIN de trading /
  aprobación en la app) aun dentro de la sesión web? Si sí, el trading automático
  no es tan libre; si no, la sesión web basta. Verificar antes de la API de compra/venta.

## Rollout

1. Fase 1 (daemon dueño-único + lock + escalera de recuperación + clasificación + jitter).
2. Medir (harness de Dot).
3. Fase 2 (WS echo) solo si ayuda. Fase 3 (QR) probablemente se descarta.
