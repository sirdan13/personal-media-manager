# Registro Interventi Post-Audit — Personal Media Manager

**Data:** 26 Dicembre 2026  
**Baseline iniziale:** `8120d9e` (`73/73` test backend verdi, `tsc -b` OK, bundle unico `973 kB` JS / `18,4 kB` CSS)

Questo documento traccia tutte le modifiche applicate a seguito dell'audit completo su sicurezza, fluidità/prestazioni, UX, UI/accessibilità, portabilità su device e compatibilità SO/browser/formati.

---

## Commit Eseguiti

| Commit | Area | Contenuto principale |
| :--- | :--- | :--- |
| `f6bc536` | **Sicurezza backend** | Nuovo modulo `backend/app/core/path_security.py`; segreto JWT persistito `0600` (fail-fast in produzione); `ALLOW_REGISTRATION`, rate limit login, timing equalization, `/auth/logout` con revoca JTI, validazione `bcrypt <= 72 byte`; validazione rigorosa `sha256` 64-hex e limiti batch/immagine (`2 MB`, `MAX_IMAGE_PIXELS=40M`); `GET /settings/backup/db` solo owner + Bearer + loopback; `browse/filesystem` solo owner; `/reveal` solo loopback; manutenzione `geotag-backfill` e `cleanup-stale-scans` filtrata per utente; protezione symlink e `O_NOFOLLOW` su `.pmm_trash/manifest.jsonl`; anti-SSRF su `ollama_base_url`; `GEMINI_API_KEY` env solo owner e `allow_cloud_images` esteso a Ollama remoto; `LIKE` escape, CSV formula neutralization, validazione hex tag, security headers e CORS ristretto; 13 nuovi test in `test_security_hardening.py` (`86/86` passati). |
| `4aa2a89` | **DB & Prestazioni backend** | PRAGMA SQLite ottimizzati (`cache_size=64 MB`, `mmap_size=256 MB`, `temp_store=MEMORY`, `journal_size_limit=64 MB`), `pool_size=20`/`max_overflow=20`, WAL configurato una sola volta e `wal_checkpoint(PASSIVE)` allo shutdown; 9 indici mancanti/composti creati (DB reale passato da 56 a **65 indici**); `get_duplicates_summary` in SQL `SUM(CASE)`; `prot_global` in `list_user_media` filtrato per `user_id`; chunking `IN (...)` (sicurezza oltre 32.766 parametri); cache LRU su disco (250 MB) ed `ETag`/`304` (`max-age=86400`) su `/thumbnail` e `/preview` con lock anti-stampede; `invalidate_dashboard_cache` collegata alle mutazioni; polling `proactive_monitor` ridotto (30s) e sweep completo cartelle locali portato da 60s a 15 min con protezione da mount vuoti; pool `FIRST_COMPLETED` e stop doppia codifica WebP in `local_scanner_service`/`ingestion_service`; limite candidati JPEG embedded in `media_preview_service`. |
| `435ed03` | **Launcher, Docker, Agent & Cross-OS** | `Avvia_Media_Manager.command`, `Arresta_Media_Manager.command`, `start_app.command` e `start.sh` hardendati: bind default `127.0.0.1`, niente `--reload`, build `frontend/dist` servito da FastAPI, log privati (`0700`/`0600`) invece di `/tmp`, arresto tramite PID file; `Personal Media Manager.app` resa portabile (path relativo al bundle); fix bug critico in `agent/scanner_agent.py` (implementato `extract_video_metadata_and_thumb` con `ffprobe`/`ffmpeg` + fallback `qlmanage`, eseguito anche su video nuovi, check `shutil.which("sips")`, skip symlink, NFC, rimossa password demo di default, warning HTTP remoto); fix loop `parent_path` Windows e discovery `/media/$USER` + `/run/media/$USER` Linux; separatori POSIX `/` in `trash_relative_path`; Docker/Nginx/requirements aggiornati (`numpy>=2.0.0`, no doppi install, utente non-root `appuser`, `npm ci`, header sicurezza + `proxy_buffering off`, `no-cache` su `index.html`, rimossa porta pubblica `8000` e `version:` deprecato). |
| `f0addb7` | **Bug Frontend, Code Splitting, Toast/401, CSS & A11y** | `React.lazy` + `Suspense` + `manualChunks` (`react`, `leaflet`, `scanner`, `icons`): bundle iniziale ridotto da **973 kB (255 kB gz)** a **264 kB (79 kB gz)** (`-73%`, zero warning); `benchmarkRunner` solo in `DEV`; `favicon.svg`, `<title>`, `viewport-fit=cover`, `theme-color`, Vite dev su `127.0.0.1`; `ToastContext` senza re-render globali (errori 9s, pause-on-hover, dedup, cap 4, `zIndex: 11000`, `role="alert"`/`aria-live`); gestione globale HTTP 401 + logout server; rimossi `&token=` dagli URL export/backup e sostituiti link `<a href=...&token=>` con download `fetch`+Blob; definite `.spin`, `.animate-spin`, `@keyframes fadeIn`, nascosto `.mobile-menu-btn` su desktop, `:focus-visible`, `prefers-reduced-motion`, `100dvh`, scrollbar Firefox, breakpoint tablet `1024px`; fix rotta `videos`, polling in pausa se tab nascosta, toast errore disconnessione, menu mobile al posto di "Altro"; fix bug in `DuplicatesView`, `LibraryView`, `MediaDetailModal`, `TrashView`, `ScansView`, `SettingsView`, `MapView`, `TutorialModal` e documentazione password demo (`DemoUser123!`). |
| `aa8eb8e` | **IA Sidebar, Scanner O(1), Marquee rAF & Docs** | Sidebar raggruppata in 4 sezioni (*Esplora*, *Proteggi*, *Archivio*, *Sistema*) con `aria-current`, `aria-label` e contrasti migliorati; coda scanner browser O(1) (no `queue.shift()`) e throttle `onProgress` a 10 Hz; marquee drag in `LibraryView` throttled con `requestAnimationFrame`; gestione errori `.catch()` su tutte le 6 chiamate `clipboard.writeText`; `loading="lazy" decoding="async"` esteso alle restanti miniature in `DuplicatesView`/`AlbumsView`/`LibraryView`; rimosso pulsante cestino dal tab backup sani (`multi_source`); documentazione di remediation. |
| `6f24bb0` | **Sessione cookie `HttpOnly` (stop `?token=` & `localStorage`)** | Cookie `pmm_session` (`HttpOnly; SameSite=Lax; Secure` su HTTPS) impostato su login/register e rimosso/revocato su logout; accettato da `get_current_user` e `get_current_user_from_header_or_query` insieme a Bearer header; rimossi `localStorage` JWT e `?token=` da tutti gli URL media frontend (caching pulito cross-session); `credentials: 'same-origin'` sui `fetch()` grezzi; test di regressione cookie (`29/29`). |
| `f71ef6f` | **Scalabilità backend P1** | Banding multi-indice esatto in `dhash_service` (`4×16-bit` per `d<=3`, `8×8-bit` per `d<=7`, **recall 100%**) al posto del loop globale O(N²), filtro file attivi e chunking miniature; streaming CSV (`StreamingResponse`) in `/duplicates/export`; parametri bbox/limit su `GET /media/map`; estensioni media backend allineate (`jxl`, `flv`, `3g2`, `mts`, `m2ts`, `mpg`, `mpeg`, `vob`, `insv`); test `test_dhash_banding.py`. |
| `6a4c16b` | **Router hash, MapView culling, Swipe & Scanner** | Hash router zero-dipendenze in `App.tsx` (`#/library`, `#/duplicates`, ecc., Back/Forward e refresh); componente `<Modal>` accessibile riusabile (`role="dialog"`, `aria-modal`, Esc, restore focus); viewport bounds culling + empty state in `MapView`; fix `createImageBitmap({ imageOrientation: 'from-image', resizeWidth })` in `thumbnailGenerator` (stop doppia rotazione e decode full-res); swipe touch in `MediaDetailModal` e `loading`/`decoding` su `BrowseView`/`BackupPlansView`. |
| `6aca601` | **PWA baseline & Docs** | `manifest.webmanifest`, `sw.js` (cache-first asset `/assets/`, network-first shell, `/api/` escluso), meta iOS/PWA in `index.html`, registrazione SW solo in produzione e aggiornamento registro remediation. |
| `4692bfe` | **Identità dischi & Privacy AI** | Marker `.pmm_volume_id` (`O_NOFOLLOW`, innocuo su mount read-only) in `Source.persistent_identifier` con blocco anti-scambio disco in `quick_verify_sources`; colonna/migrazione `allow_cloud_metadata` su `ai_settings` (Gemini & Ollama remoti); difesa da prompt injection indiretto nei system prompt AI; `test_volume_and_privacy.py`. |
| `0616a79` | **Indice Full-Text SQLite FTS5** | Tabella virtuale `files_fts` (`unicode61 remove_diacritics 2`) con trigger `INSERT`/`UPDATE`/`DELETE` indicizzati su `files.rowid` (`O(log N)`) su filename, path, estensione, EXIF make/model/lens, luogo e `YYYY-MM`; attivo su `list_user_media` con fallback `ILIKE`. Benchmark reale su **203.392 file**: `2024*` → 8.184 media in **13,2 ms**, `iphone*` → 42.002 media in **104,6 ms**. |
| *Ultimo commit* | **Scanner RAM, Timeout Video & Privacy UI** | Rilascio immediato di `thumbnailDataUrl` dopo streaming callback in `scannerEngine` (stop crescita heap GB-scale a 100k file); cleanup `clearTimeout` + guard `settled` in `metadataExtractor` e `thumbnailGenerator`; toggle `allow_cloud_metadata` in `SettingsView`; conferma rimozione elemento in `BackupPlansView`. |

---

## Variabili d'Ambiente Consigliate

| Variabile | Default locale | Produzione / Docker | Scopo |
| :--- | :--- | :--- | :--- |
| `ENV` | `local` | `production` | Abilita fail-fast segreti, disabilita CORS regex e `/docs` |
| `JWT_SECRET_KEY` | auto-generata in `<STORAGE_DIR>/.jwt_secret` (`0600`) | **Obbligatoria** (≥ 32 char) | Firma JWT |
| `ALLOW_REGISTRATION` | `true` | `false` | Consente registrazione nuovi account oltre al primo |
| `ENABLE_API_DOCS` | `true` | `false` | Espone `/docs`, `/redoc`, `/openapi.json` |
| `ALLOWED_SOURCE_ROOTS` | *(vuoto: blocca dir di sistema)* | es. `/media/photos,/media/backup` | Allowlist rigida per `browse/filesystem` e `root_path` fonti |
| `ALLOWED_OLLAMA_HOSTS` | `localhost,127.0.0.1,::1` | esplicito | Prevenzione SSRF per Ollama |
| `ADMIN_EMAIL` | *(primo utente creato)* | email owner | Identifica l'amministratore per backup DB e browse FS host |
| `PMM_HOST` / `PMM_PORT` | `127.0.0.1` / `8000` | — | Override bind launcher macOS |

---

## Passi Manuali Consigliati Dopo il Riavvio

1. Riavviare PMM con il nuovo [`Avvia_Media_Manager.command`](../Avvia_Media_Manager.command) per chiudere il vecchio processo su `0.0.0.0:8000 --reload`, applicare `journal_size_limit` al WAL e poi eliminare il vecchio log `/tmp/pmm_backend.log` (che conteneva JWT emessi prima dell'hardening).
2. Se si intende esporre l'app su LAN o Tailscale, anteporre un reverse proxy HTTPS (es. `tailscale serve` o Caddy) e configurare `ALLOWED_SOURCE_ROOTS` e `ALLOW_REGISTRATION=false`.
3. Per miniature video e decoding HEIC/RAW fuori da macOS, installare `ffmpeg`/`ffprobe` e gli extra opzionali `pillow-heif` / `rawpy`.

---

## Backlog Strategico Residuo (Lungo Termine)

- **Sicurezza:** cifratura `ai_settings.api_key` a riposo (Fernet / macOS Keychain).
- **Scala estrema (250k–1M media):** colonne denormalizzate `copies_count`/`distinct_sources_count` al posto di `prot_global`, background job asincroni con barra progresso e cancellazione per `compact`/`backup-copy`/`geotag-backfill`.
- **Frontend architetturale:** virtualizzazione liste/griglie (`@tanstack/react-virtual`), Web Worker pool + `OffscreenCanvas` nello scanner browser, adozione estesa di `<Modal>` per sostituire i `window.confirm`/`prompt`, unificazione dei due Cestini e delle due Guide, decomposizione dei 5 componenti monolitici e migrazione progressiva degli inline style a token CSS.
- **Portabilità & dati:** migrazioni reali con **Alembic**, export/import completo (DB + miniature), e pacchetto desktop (es. Tauri) o immagine Docker NAS con `ffmpeg`/`pillow-heif`.
