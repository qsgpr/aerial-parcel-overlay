"""
Uses Google Gemini vision to detect property parcel boundaries directly
from an aerial image.

The model receives the aerial image + property context and returns
pixel-coordinate polygons for each parcel it identifies.
Those are then converted to lat/lng for the overlay system.
"""

import os
import io
import json
import math
import time
from pathlib import Path
from PIL import Image

from google import genai
from google.genai import types

from overlay import compute_bounding_box, latlon_to_pixel, detect_footer_height

MAX_VISION_DIM = 1024

# Try models in order — fall back if one is rate-limited or unavailable
VISION_MODELS = [
    "models/gemini-2.5-flash",
    "models/gemini-2.0-flash",
    "models/gemini-2.0-flash-lite",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        env_path = Path(__file__).parent / ".env"
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                if line.startswith("GEMINI_API_KEY="):
                    key = line.split("=", 1)[1].strip()
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY not found. Add it to .env:\n"
            "  GEMINI_API_KEY=AIza..."
        )
    return key


def _resize_for_vision(img: Image.Image) -> tuple:
    """Downscale so longest side = MAX_VISION_DIM. Returns (img, scale)."""
    w, h  = img.size
    scale = MAX_VISION_DIM / max(w, h)
    if scale >= 1.0:
        return img, 1.0
    return img.resize((int(w * scale), int(h * scale)), Image.LANCZOS), scale


def _pil_to_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _build_prompt(address: str, year: int, cx: int, cy: int, w: int, h: int) -> str:
    return f"""You are analyzing a {year} aerial photograph ({w}×{h} pixels) centered on {address}.

A yellow circle marks the approximate center of the target property at pixel ({cx}, {cy}).

Task: Identify and trace the boundaries of the land parcels that belong to {address}. There may be 1–5 adjacent lots that are part of the same property.

Look for: fence lines, curb edges, changes in land use or pavement color, shadow lines between lots.

Return ONLY a valid JSON object (no markdown, no explanation):
{{
  "parcels": [
    {{
      "label": "brief description",
      "pixels": [[x1,y1],[x2,y2],[x3,y3],[x4,y4],...]
    }}
  ],
  "confidence": "high|medium|low",
  "notes": "what you see and how you identified the boundaries"
}}

Constraints:
- x must be 0–{w}, y must be 0–{h}, all integers
- At least 4 points per parcel
- Return ONLY the JSON — nothing else"""


def _mercator_y(lat_deg: float) -> float:
    return math.log(math.tan(math.pi / 4 + math.radians(lat_deg) / 2)) * 6378137.0


def _merc_to_lat(merc_y: float) -> float:
    return math.degrees(2 * math.atan(math.exp(merc_y / 6378137.0)) - math.pi / 2)


# ---------------------------------------------------------------------------
# Main detection function
# ---------------------------------------------------------------------------

def detect_boundaries_vision(
    image_path: Path,
    address:    str,
    year:       int,
    lat:        float,
    lng:        float,
    buffer_m:   float,
) -> dict:
    """
    Sends the aerial image to Gemini and returns detected parcel boundaries.

    Returns:
    {
      "parcels": [{"label": str, "pixels": [(x, y), ...]}, ...],
      "confidence": "high"|"medium"|"low",
      "notes": str,
      "latlon_boundaries": [[(lat, lng), ...], ...]
    }
    """
    client = genai.Client(api_key=_load_api_key())

    img      = Image.open(image_path).convert("RGB")
    w, h     = img.size
    footer_h = detect_footer_height(img)
    eff_h    = h - footer_h
    bbox     = compute_bounding_box(lat, lng, buffer_m)

    cx, cy         = latlon_to_pixel(lat, lng, bbox, w, eff_h)
    vis_img, scale = _resize_for_vision(img)
    vis_w, vis_h   = vis_img.size
    cx_vis = int(cx * scale)
    cy_vis = int(cy * scale)

    prompt    = _build_prompt(address, year, cx_vis, cy_vis, vis_w, vis_h)
    img_bytes = _pil_to_bytes(vis_img)
    img_part  = types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg")

    # Try each model in order, retrying once on rate-limit
    raw_text = None
    for model_name in VISION_MODELS:
        for attempt in range(2):
            try:
                print(f"  [Gemini] {year}: {model_name} ({vis_w}×{vis_h}) …")
                response = client.models.generate_content(
                    model    = model_name,
                    contents = [prompt, img_part],
                )
                raw_text = response.text.strip()
                break
            except Exception as e:
                err = str(e)
                if "429" in err or "RESOURCE_EXHAUSTED" in err or "quota" in err.lower():
                    if attempt == 0:
                        print(f"  [Gemini] rate-limited on {model_name}, waiting 15s …")
                        time.sleep(15)
                        continue
                    print(f"  [Gemini] {model_name} quota exceeded, trying next model …")
                else:
                    print(f"  [Gemini] {model_name} error: {e}")
                break
        if raw_text is not None:
            break

    if raw_text is None:
        print("  [Gemini] all models failed")
        return {"parcels": [], "confidence": "low", "notes": "all models failed",
                "latlon_boundaries": []}

    # Strip markdown fences if the model added them anyway
    if "```" in raw_text:
        raw_text = "\n".join(
            l for l in raw_text.splitlines()
            if not l.strip().startswith("```")
        )

    try:
        result = json.loads(raw_text)
    except json.JSONDecodeError as e:
        print(f"  [Gemini] JSON parse error: {e}")
        print(f"  Raw: {raw_text[:400]}")
        return {"parcels": [], "confidence": "low", "notes": "parse error",
                "latlon_boundaries": []}

    confidence = result.get("confidence", "low")
    print(f"  [Gemini] confidence={confidence} | {result.get('notes','')}")

    # Scale pixel coords back to original image space → convert to lat/lng
    latlon_boundaries = []
    for parcel in result.get("parcels", []):
        raw_pixels  = parcel.get("pixels", [])
        orig_pixels = [(int(x / scale), int(y / scale)) for x, y in raw_pixels]
        parcel["pixels"] = orig_pixels

        ring = []
        for px, py in orig_pixels:
            lng_pt  = bbox["west"] + (px / w) * (bbox["east"] - bbox["west"])
            y_north = _mercator_y(bbox["north"])
            y_south = _mercator_y(bbox["south"])
            merc_y  = y_north - (py / eff_h) * (y_north - y_south)
            lat_pt  = _merc_to_lat(merc_y)
            ring.append((lat_pt, lng_pt))

        if ring:
            latlon_boundaries.append(ring)
            print(f"    '{parcel['label']}': {len(orig_pixels)} pts")

    result["latlon_boundaries"] = latlon_boundaries
    return result


# ---------------------------------------------------------------------------
# Standalone test — runs on 2023 image only
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    result = detect_boundaries_vision(
        image_path = Path("output/images/page_21_2023.png"),
        address    = "20 Temple Avenue, Hackensack, New Jersey 07601",
        year       = 2023,
        lat        = 40.90080,
        lng        = -74.04010,
        buffer_m   = 402,
    )
    print(f"\n{len(result['parcels'])} parcel(s) detected")
    print(f"Confidence : {result['confidence']}")
    print(f"Notes      : {result['notes']}")
