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
1. Copy `config/engine.example.json` to `config/engine.json` and `.env.example` to `.env`.
2. Set `tts.provider = "cartesia"` and provide `CARTESIA_API_KEY` + `CARTESIA_VOICE_ID`.
3. Keep `asr.enabled = true`. Every spoken scene is cached by content hash in `.cache/tts/` and back-transcribed with `faster-whisper` (`small`, `int8`). Critical words, numbers, and sentence coverage are verified before `narration_verified` becomes `true`.
4. To use another TTS engine (Azure, ElevenLabs, Edge-TTS, CosyVoice), set `tts.provider = "custom_cmd"` with `{text_file}` and `{out_wav}` placeholders.

## 4. Background Music (Optional)
Drop royalty-free / licensed `.mp3` or `.wav` tracks into `assets/music/`. The mixer loops and ducks them to `-24 dB` automatically under narration before two-pass EBU R128 mastering (`-16 ± 1 LUFS`, `<= -1.5 dBTP`).

## 5. Connecting Postiz (Official API Scheduler)
1. Create your Postiz account (cloud or self-hosted) and connect Instagram, Facebook Page, Threads, YouTube, TikTok, and X via official OAuth inside Postiz.
2. Fetch connected channel IDs: `curl -H "Authorization: $POSTIZ_API_KEY" https://api.postiz.com/public/v1/integrations`
3. Map each channel ID in `config/engine.json` under `publishing.postiz.integrations`.
4. Keep `publishing.default_mode = "draft"` for the first week so you can eyeball drafts in Postiz before promoting to `schedule`.
5. Run:
   ```bash
   python engine.py publish examples/campaign.json --adapter postiz --mode draft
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
