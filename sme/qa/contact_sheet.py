"""Generate labeled contact sheets of key video frames for visual inspection."""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def make_contact_sheet(
    mp4_path: Path,
    out_png: Path,
    duration_s: float,
    timestamps: list[float] | None = None,
    safe_zone: dict | None = None,
    cols: int = 4,
) -> Path:
    if not timestamps:
        n = 8
        timestamps = [round(max(0.2, min(duration_s - 0.25, duration_s * (i + 0.5) / n)), 2) for i in range(n)]

    out_png.unlink(missing_ok=True)
    tmp_dir = out_png.parent / ".cs_frames"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    thumbs: list[tuple[float, Image.Image]] = []
    tw, th = 270, 480
    for idx, ts in enumerate(timestamps):
        fp = tmp_dir / f"t_{idx:02d}.png"
        fp.unlink(missing_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{ts:.2f}",
             "-i", str(mp4_path), "-frames:v", "1", "-vf", f"scale={tw}:{th}", str(fp)],
            check=True, timeout=45,
        )
        if fp.exists():
            im = Image.open(fp).convert("RGB")
            fp.unlink(missing_ok=True)
            thumbs.append((ts, im))
    try:
        tmp_dir.rmdir()
    except OSError:
        pass

    if not thumbs or len(thumbs) != len(timestamps):
        raise RuntimeError("incomplete video contact sheet")

    rows = (len(thumbs) + cols - 1) // cols
    pad = 16
    sheet = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + pad + 26) + pad), (18, 28, 24))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 16, index=3)
    except OSError:
        font = ImageFont.load_default()

    sx, sy = tw / 1080.0, th / 1920.0
    for idx, (ts, im) in enumerate(thumbs):
        r, c = divmod(idx, cols)
        x = pad + c * (tw + pad)
        y = pad + r * (th + pad + 26)
        sheet.paste(im, (x, y))
        if safe_zone:
            x0 = x + int(safe_zone["left"] * sx)
            y0 = y + int(safe_zone["top"] * sy)
            x1 = x + int((1080 - safe_zone["right"]) * sx)
            y1 = y + int((1920 - safe_zone["bottom"]) * sy)
            d.rectangle((x0, y0, x1, y1), outline=(90, 220, 200), width=1)
        d.text((x + 4, y + th + 4), f"t={ts:.2f}s", fill=(235, 232, 220), font=font)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png, quality=90)
    return out_png
