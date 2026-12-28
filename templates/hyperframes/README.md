# HyperFrames Creative Mode Templates

Use these templates for the **30% Creative Mode** budget (brand films, experimental hooks, kinetic typography, seamless loops).
Regular **70% Template Mode** episodes should use the Python Pillow templates (`quiz_challenge`, `common_mistake`, `parent_insight`, `exam_sprint`, `product_showcase`) for near-zero token cost and fast deterministic renders.

## Safe-zone contract (1080×1920)
- `left: 84px`, `right: 172px`, `top: 230px`, `bottom: 440px`
- Append `?safe=1` when previewing to show the dashed safe-zone border.
- Expose `window.__seek(seconds)` so the deterministic Playwright fallback works identically even if `npx hyperframes` is not installed.

## Install HeyGen HyperFrames CLI (optional)
```bash
npx hyperframes --version
```
When available, `engine.py render` runs `npx hyperframes check` and `npx hyperframes render` automatically before our FFmpeg normalization and QA gate.
