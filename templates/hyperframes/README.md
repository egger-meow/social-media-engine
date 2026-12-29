# HyperFrames Creative Mode Templates

Use these templates for the **30% Creative Mode** budget (brand films, experimental hooks, kinetic typography, seamless loops).
Regular **70% Template Mode** episodes should use the Python Pillow templates (`quiz_challenge`, `common_mistake`, `parent_insight`, `exam_sprint`, `product_showcase`) for near-zero token cost and fast deterministic renders.

## Safe-zone contract (1080×1920)
- `left: 84px`, `right: 172px`, `top: 230px`, `bottom: 440px`
- Inspect the safe-zone overlay on the generated contact sheet.
- Expose `window.__seek(seconds)` for offline Chromium previews. The fallback lacks a CLI layout check and cannot pass the release gate.

## Install HeyGen HyperFrames CLI (optional)
```bash
npm install --prefix .cache/hf --no-fund --no-audit --ignore-scripts hyperframes@0.10.81
python engine.py render examples/kinetic.json --json
```
The engine prefers the project-local CLI, then a preinstalled `hyperframes` executable. It runs check and render before FFmpeg normalization. Read the logs in each episode directory. Use trusted compositions only. The bundled template accepts hook text, sentence, hint, closing and a single voice.full track with separate say/show. Keep the opening short enough to fit the example and subtitle. Custom HTML requires a network-isolated sandbox without secrets.
