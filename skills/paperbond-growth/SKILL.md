---
name: paperbond-growth
description: Run PaperBond's weekly agent-native short-form video and carousel growth engine using minimal tokens, premium editorial templates, and strict Meta safety rules.
---

# PaperBond Growth Skill

Use this skill whenever generating, validating, rendering, analyzing, or preparing organic campaigns for **PaperBond (紙屬英文)** (`https://paperbond.jjmowlab.com/`).

## Golden Rules
1. Never directly post, log in, or automate Instagram, Facebook, or Threads browsers/cookies. Run as SME_ROLE=creative. Export offline only. Never request publisher secrets, change roles or run publisher jobs.
2. Verify claims against `brands/paperbond/claims.json`. No guaranteed scores, no uncited percentages/error rates, no fabricated testimonials, no unapproved pricing/founder claims.
3. Work in weekly batches (`7 short_video + 3 carousel`, 70% Template Mode / 30% Creative Mode). Always read `engine.py brief --json` first instead of scanning raw logs.
4. Separate `voice` `{"say": ..., "show": ...}` for polyphones or mixed English/numbers.
5. Check every `qa_report.json` and `contact_sheet.png` before publishing. Never override a failed QA gate.

## Commands
- Brief: `.venv/bin/python engine.py brief --brand paperbond --json`
- Validate: `.venv/bin/python engine.py validate <campaign.json> --json`
- Render: `.venv/bin/python engine.py render <campaign.json> --json`
- Plan: `.venv/bin/python engine.py plan <campaign.json> --json`
- Export bundle: `.venv/bin/python engine.py publish <campaign.json> --adapter export --json`
- Local readiness: `.venv/bin/python engine.py doctor --json` and `.venv/bin/python engine.py publish <campaign.json> --adapter export --dry-run --json`
- Log learning: `.venv/bin/python engine.py learn add --week <YYYY-Www> --topic <t> --url <u> --takeaways "a|b" --json`
- Experiments: `.venv/bin/python engine.py experiment create --id <id> --hypothesis <h> --variable <v> --control <c> --variant <t> --json`

See `docs/GROKBOT_GUIDE.md`, `docs/GROWTH_PLAYBOOK.md`, and `brands/paperbond/hooks.json` for templates and creative hooks.

Before rendering, use `python engine.py studio examples/campaign.json --json` with the current campaign path. Preview alternate hooks using the openings map. Select one with `python engine.py pick INPUT EPISODE HOOK NEW_FILE`. Keep new experiments on unique episode IDs. Re-run studio after render for offline visual review. Never infer live publication from export or the proposed schedule. Stop on unknown or sending and report the episode and platform. Never switch to a browser to recover.
