# PaperBond Social Media Engine

## v0.4.0

從 [實作計畫與驗收手冊](docs/V04.md) 開始。先用 `python engine.py brief --compact --json` 讀取下一輪策略，再以 `python engine.py product-check ../eng-tutor-saas --json` 對照已核閱的產品程式。Reviewer 的五張輪播限內部審稿。正式發布金鑰只交給獨立 Publisher。

- [問句與指令開場實驗](examples/kinetic.json) · [公開試讀展示](examples/product-demo.json) · [Reviewer 公開示例實錄](examples/reviewer-demo.json) · [Reviewer 教學輪播](examples/reviewer-preview.json)
- [研究筆記](examples/research.json) · [Windows 本機配音](config/windows-voice.json) · [容器隔離檢查](scripts/isolation-check.py)

Agent-native organic marketing engine for **紙屬英文 PaperBond** (`https://paperbond.jjmowlab.com/`).

**Design philosophy**: Grokbot owns creative direction, hooks, experiments, and weekly learning. Deterministic Python + Pillow + HyperFrames + FFmpeg + SQLite own validation, TTS caching, ASR back-transcription, motion rendering, LUFS mastering, QA gating, scheduling, and retry reconciliation — minimizing LLM token burn while maintaining editorial, Apple-clean PaperBond aesthetics.

## Non-Negotiable Safety Boundary
Grokbot must **never** directly post, schedule, log in, or automate Instagram, Facebook, or Threads browser interfaces or cookies. Enforced in code by [`sme/policy.py`](sme/policy.py): only `export` (offline human-scheduling bundle) and `postiz` (official Postiz Public API v1) are permitted, and publishing fails closed if QA or narration ASR verification fails.

## Architecture
- `brands/paperbond/` — Verified brand palette/fonts (`brand.json`), claims whitelist (`claims.json`), seed hook library (`hooks.json`).
- `sme/policy.py` — Hard-coded Meta browser ban and fail-closed QA publish guard.
- `sme/validate.py` — Schema checks, claims/fearmongering/pricing linter, English sanity checks, polyphone hints, and `fontTools` glyph coverage check.
- `sme/audio/` — Pure NumPy procedural editorial SFX, hash-cached TTS (`cartesia` / `custom_cmd` / `silent`), `faster-whisper` ASR verifier, two-pass FFmpeg `-16 ± 1 LUFS` mastering.
- `sme/render/` — 5 reusable editorial short-video templates (`quiz_challenge`, `common_mistake`, `parent_insight`, `exam_sprint`, `product_showcase`), 4:5 carousel studio, Deep Coast covers, HyperFrames Creative Mode bridge, and allowlisted Playwright product demo recorder.
- `sme/qa/` — `ffprobe` spec gate, LUFS/clipping/tail checks, safe-zone audit, glyph audit, labeled contact sheet generator.
- `sme/captions.py` — Platform-specific copy, hashtags, CTAs, and UTM links for IG, FB, Threads, YT Shorts, TikTok, and X.
- `sme/publish/` — Offline `ExportAdapter` bundle generator and official `PostizAdapter` with SQLite idempotency & backoff retries.
- `sme/analytics/` — CSV/JSON metrics importer, Postiz analytics sync, Taiwan junior-high exam calendar hints, and ultra-compact `brief` for Grokbot.
- `templates/hyperframes/` — Creative Mode HTML/CSS starter using exact PaperBond CSS tokens.
- `skills/paperbond-growth/SKILL.md` — Drop-in skill file for Grokbot.

## Quick Start
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 1. Validate campaign (schema, claims whitelist, English, CJK glyphs)
.venv/bin/python engine.py validate examples/campaign.json

# 2. Render all 5 video templates + 2 carousels (cached by content hash)
.venv/bin/python engine.py render examples/campaign.json

# 3. Review QA summary & contact sheets under out/pb_w01/<episode_id>/contact_sheet.png
.venv/bin/python engine.py qa examples/campaign.json

# 4. Generate schedule + captions + UTM links, or export human-scheduling bundles
.venv/bin/python engine.py plan examples/campaign.json
.venv/bin/python engine.py publish examples/campaign.json --adapter export

# 5. Generate compact strategic brief for Grokbot's next weekly batch
.venv/bin/python engine.py brief --brand paperbond --compact --json
```

See [`AGENTS.md`](AGENTS.md), [`docs/OPERATIONS.md`](docs/OPERATIONS.md), [`docs/GROKBOT_GUIDE.md`](docs/GROKBOT_GUIDE.md), and [`docs/GROWTH_PLAYBOOK.md`](docs/GROWTH_PLAYBOOK.md).

## Offline editorial desk

Run from a source checkout with Python 3.11+, FFmpeg, ffprobe and fonts-noto-cjk.

```sh
python engine.py studio examples/campaign.json --json
python engine.py pick examples/campaign.json ep02_mistake_agree agree_b selected.json
python engine.py render selected.json
python engine.py studio selected.json --json
python engine.py qa selected.json
python engine.py publish selected.json --adapter export
```

Open the reported index.html locally. Studio previews the first scene at 1.5 seconds without calling TTS, encoding video or contacting social services. Put alternative openings in the campaign's top-level openings map keyed by episode ID. Include a unique id, type, text, hypothesis and optionally say. Pick creates a new file and updates narration. Use it before scheduling. Keep IDs unique across batches because SQLite tracks one publication per episode ID, platform and adapter. For a separate experiment allocate a new episode ID.

The example has five shorts and two five-slide carousels. The plan excludes YouTube carousels and X sets over four images. Check actual platform/account capabilities separately. Treat the plan as a proposal. Review the copy, contact sheets and video before any live run. The silent provider produces effects-only previews and cannot pass the Postiz narration check.

## Reliability checks · v0.3

Use Linux with Python 3.11+, FFmpeg, ffprobe and Noto CJK. The creative worker now defaults to offline export. Keep Postiz credentials on a separate account. Read [operations](docs/OPERATIONS.md) before upgrading a publisher.

```sh
python engine.py doctor --json
make check
make rehearsal
python engine.py queue --json
python engine.py backup state/snapshot.sqlite3 --json
```

Rehearsal uses a temporary database, local templates, silent narration and a separate cache. It checks repeat renders, the review page, export counts and SQLite backup. It does not authorize social accounts or verify live delivery. The default runs the full example batch. Set `CAMPAIGN=path/to/batch.json` to test a smaller built-in campaign.

Plan seven days with multiple slots by setting `day_offset` (zero-based) and `time_local` (24-hour local time) per episode. For example, set a carousel to `{"day_offset": 0, "time_local": "12:30"}` and the first short to `{"day_offset": 0, "time_local": "20:30"}`. Omitted offsets default to the episode's index. Per-episode times override the CLI default. Duplicate times on the same platform are rejected.
