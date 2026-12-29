# PaperBond Social Media Engine — Operations Manual

## 1. Non-negotiable Meta Publishing Safety Boundary
- Grokbot **must NEVER** open, log into, scrape, click, or automate posting on Instagram, Facebook, Threads, or Meta Business Suite via browser automation, session cookies, or stealth tooling.
- `sme/policy.py` enforces this in code:
  - Only `export` (offline human-scheduling bundle) and `postiz` (Postiz Public API v1) are allowed adapters.
  - Any adapter name matching browser/playwright/puppeteer/selenium/cookie/session/stealth/unofficial raises `PolicyViolation`.
  - Network publishing fails closed unless `publishing.enabled: true`, `POSTIZ_API_KEY` is present, integration ID is mapped, QA passed, AND `narration_verified: true`.

## 2. Environment Setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Optional for production voice verification & web product demos:
pip install faster-whisper playwright
```
System dependencies: `ffmpeg`, `ffprobe`, `fonts-noto-cjk` / `fonts-noto-cjk-extra` (Traditional Chinese index `3`).

## 3. Production Voice (Cartesia + faster-whisper)
1. Copy `config/engine.example.json` to `config/engine.json`. Inject secrets separately by role.
2. Set `tts.provider = "cartesia"` and provide `CARTESIA_API_KEY` + `CARTESIA_VOICE_ID`.
3. Keep `asr.enabled = true`. Every spoken scene is cached by content hash in `.cache/tts/` and back-transcribed with `faster-whisper` (`small`, `int8`). Critical words, numbers, and sentence coverage are verified before `narration_verified` becomes `true`.
4. To use another TTS engine (Azure, ElevenLabs, Edge-TTS, CosyVoice), set `tts.provider = "custom_cmd"` with `{text_file}` and `{out_wav}` placeholders.

## 4. Background Music (Optional)
Drop royalty-free / licensed `.mp3` or `.wav` tracks into `assets/music/`. The mixer loops and ducks them to `-24 dB` automatically under narration before two-pass EBU R128 mastering (`-16 ± 1 LUFS`, `<= -1.5 dBTP`).

## 5. Connecting Postiz (Official API Scheduler)
1. Create your Postiz account (cloud) and connect Instagram, Facebook Page, Threads, YouTube, TikTok, and X via official OAuth inside Postiz.
2. Fetch connected channel IDs: `curl -H "Authorization: $POSTIZ_API_KEY" https://api.postiz.com/public/v1/integrations`
3. Map each channel ID in `config/engine.json` under `publishing.postiz.integrations`.
4. Use `SME_ROLE=publisher` on the isolated publisher only. Set `publishing.enabled=true` there and retain draft mode for the first week so you can eyeball drafts in Postiz before promoting to `schedule`.
5. Dry-run first, then use the same explicit date for the approved operation.
   ```bash
   python engine.py publish examples/campaign.json --adapter postiz --mode draft --dry-run --json
   python engine.py reconcile examples/campaign.json --adapter postiz
   ```

## 6. Recommended Cron Jobs (Zero LLM Tokens!)
```cron
# Every morning at 09:00 Asia/Taipei: retry any transient upload failures
0 9 * * * cd /path/to/social-media-engine && .venv/bin/python engine.py reconcile campaigns/current.json --adapter postiz --json

# Every Sunday at 19:00 Asia/Taipei: sync Postiz analytics & prepare weekly Grokbot brief
0 19 * * 0 cd /path/to/social-media-engine && .venv/bin/python engine.py metrics sync --json
```

## 7. HyperFrames Creative Mode (30% Budget)
Optional: ensure Node 22+ and `npx hyperframes` are available for HTML/CSS/GSAP motion pieces under `templates/hyperframes/`. When `npx hyperframes` is absent, `sme/render/hyperframes.py` deterministically falls back to headless Chromium stepping `window.__seek(t)`.

## 8. Product Demos (Authorized URLs Only)
`sme/render/product_demo.py` only allows `paperbond.jjmowlab.com`, `localhost`, and `127.0.0.1`:
```bash
python engine.py demo capture https://paperbond.jjmowlab.com/ --out out/demo/pb_home.mp4 --duration 6
```
Never log into private student accounts or record student PII.

## Recovery and migration

- Re-render after upgrading. Old reports lack the campaign, episode and media hashes. The hashes detect changes in a trusted local workspace. Never accept third-party QA files as approvals. Do not run render and publish concurrently on the same folder.
- Only the Postiz cloud URL is enabled. Keep the API key and publishing configuration on an isolated publisher host. Give the creative worker neither secrets nor logged-in browser profiles. Execute custom projects only in a sandbox without credentials or external network access.
- Postiz requires verified narration even if a legacy config tries to disable it. A preflight checks all selected episodes before the first upload. Use the same explicit start date and time for plan and publish.
- An interrupted reservation remains sending. Timeouts or malformed responses after submitting a post leave unknown. Check the Postiz queue and remote account manually before resolving either state. A new submission or --force cannot bypass the hold. Only pre-submit failures with matching payload are retryable. Reconcile defaults to draft. Pass the original --mode schedule or now explicitly if needed. Promote existing drafts in Postiz instead of sending a second post.

## v0.3 deployment and recovery

Run creative and publishing workers under separate Linux accounts. The role variable guards accidental calls. Actual isolation depends on filesystem permissions, credentials and network policy. Keep the creative account away from publisher keys, browser profiles, publisher code, the publishing database and the service manager. Use only local filesystems with working advisory locks for caches and SQLite.

1. Creative worker uses the default `SME_ROLE=creative`. Never provide Postiz credentials there. Set a separate Cartesia key only when using paid voice production. A custom TTS template is an argument list. Use an executable wrapper for shell pipelines. The first run after upgrade may regenerate legacy speech cache entries that lack checksums.
2. Inspect the final copy, visuals and sound. Move approved campaigns and render directories into a publisher-owned location that the creative worker cannot change. Keep the publisher checkout and configuration independently trusted. QA hashes detect changed inputs in a trusted workspace. They do not authenticate a third party. Never run creative scripts on the publisher. Keep episode IDs globally unique and freeze published versions for attribution.
3. On the publisher alone export `SME_ROLE=publisher`, the API key, `SME_CONFIG`, `SME_DB` and `SME_OUT`. Keep this state database persistent across restarts. Restrict outgoing requests to Postiz. Start with `doctor --json`. Local failures cause nonzero exit. Voice and network readiness are separate lists. No credentials are tested remotely. Use `publish ... --adapter postiz --dry-run --json` with the exact intended mode, date, timezone and targets. This checks local prerequisites only. Scheduling in the past is rejected.
4. Run `queue --json` after any interruption. It shows totals and up to 20 items needing attention. A Postiz response with an ID in now mode means submitted. Confirm publication independently. A held or changed item must be reviewed in Postiz before any replacement. Do not clear the database or invent a new ID to bypass a hold.
5. Use `backup /private/path/new.sqlite3 --json` before upgrades. It includes WAL transactions, validates the copy and refuses overwrite. To recover, stop all workers, verify the snapshot and restore to a fresh database path. Point SME_DB at that path. Check remote state for actions after the snapshot before restarting. Back up approved media, configuration and campaign JSON separately.

### Metrics

CSV and JSON imports are cumulative snapshots, not deltas. Use a timezone-aware ISO timestamp for captured_at, nonnegative counts and completion_rate between 0 and 1. Supply only observed fields. Invalid rows roll back the entire file. The brief uses one observation per episode and platform, combining each field's newest reported value in the window. Thus repeat imports do not inflate sample size, though they retain history. Missing values are null. Older records lack presence metadata and retain legacy zeros. Views reflect lifetime totals observed within the window, not incremental views earned in the window. Postiz sync accepts recognized numeric fields in flat responses. Unsupported shapes are reported as errors. Check account-specific responses before enabling recurring sync.
