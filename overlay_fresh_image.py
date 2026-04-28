"""
Generate overlay on a fresh Google Maps aerial image.

Correctly uses Web Mercator math to derive the bounding box from the image's
center + zoom level, so parcel coordinates map to the right pixels.
"""

import math
from pathlib import Path
from PIL import Image, ImageDraw

from extract_pages import load_config
from fetch_parcel import fetch_parcel_boundaries
from overlay import latlon_to_pixel, METRES_PER_DEG_LAT, metres_per_deg_lon

BASE_DIR   = Path(__file__).parent
SHOTS_DIR  = BASE_DIR / "output" / "aerial_screenshots"
OUTPUT_DIR = BASE_DIR / "output" / "overlaid"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

R = 6378137.0  # WGS-84 Earth radius in metres (Web Mercator uses this)

FILL_COLOR    = (0, 200, 80, 55)
OUTLINE_COLOR = "#00C853"
LINE_WIDTH    = 4


def mercator_bbox(center_lat: float, center_lng: float, zoom: int,
                  img_w: int, img_h: int) -> dict:
    """
    Return the exact bounding box (north/south/east/west in WGS-84 degrees)
    for a Google Static Maps image.

    Google Maps tiles are Web Mercator (EPSG:3857).
    At zoom z the full earth fits in 256 * 2^z pixels.
    Resolution: m_per_px = 2*pi*R / (256 * 2^z)  (Mercator metres per pixel)
    """
    m_per_px = 2 * math.pi * R / (256 * 2 ** zoom)

    # Center in Mercator metres
    x_c = math.radians(center_lng) * R
    y_c = math.log(math.tan(math.pi / 4 + math.radians(center_lat) / 2)) * R

    # Image corners in Mercator metres
    x_west  = x_c - (img_w / 2) * m_per_px
    x_east  = x_c + (img_w / 2) * m_per_px
    y_north = y_c + (img_h / 2) * m_per_px
    y_south = y_c - (img_h / 2) * m_per_px

    # Convert back to degrees
    def merc_to_lat(y): return math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)
    def merc_to_lng(x): return math.degrees(x / R)

    return {
        "north": merc_to_lat(y_north),
        "south": merc_to_lat(y_south),
        "east":  merc_to_lng(x_east),
        "west":  merc_to_lng(x_west),
    }


def find_latest_screenshot(zoom: int) -> Path:
    """Return the screenshot file for a given zoom level."""
    pattern = f"*_z{zoom}.png"
    matches = sorted(SHOTS_DIR.glob(pattern))
    if not matches:
        raise FileNotFoundError(
            f"No screenshot at zoom {zoom} in {SHOTS_DIR}.\n"
            f"Run: python3 fetch_static_map.py"
        )
    return matches[-1]


def main(zoom: int = 18):
    config = load_config(BASE_DIR / "property_config.json")

    center_lat = 40.900755
    center_lng = -74.040144

    print(f"Overlay on Google Maps aerial — zoom {zoom}")
    print(f"  Center: ({center_lat}, {center_lng})\n")

    # Load the matching screenshot
    img_path = find_latest_screenshot(zoom)
    print(f"  Image: {img_path.name}")
    img  = Image.open(img_path).convert("RGB")
    w, h = img.size
    print(f"  Size:  {w}×{h} px\n")

    # Compute exact bounding box from zoom level (proper Mercator math)
    bbox = mercator_bbox(center_lat, center_lng, zoom, w, h)
    print(f"Bounding box:")
    print(f"  North: {bbox['north']:.7f}   South: {bbox['south']:.7f}")
    print(f"  East:  {bbox['east']:.7f}    West:  {bbox['west']:.7f}")

    # Coverage sanity check
    width_m  = (bbox["east"]  - bbox["west"])  * metres_per_deg_lon(center_lat)
    height_m = (bbox["north"] - bbox["south"]) * METRES_PER_DEG_LAT
    print(f"  Coverage: {width_m:.0f}m × {height_m:.0f}m  "
          f"({w/width_m:.1f} px/m)\n")

    # Fetch parcel boundaries — auto-discovers lots if lot_ids not in config
    print("Fetching parcel boundaries...")
    boundaries = fetch_parcel_boundaries(
        lat            = center_lat,
        lng            = center_lng,
        radius_m       = 80,
        address_filter = config.get("address", ""),
        lot_ids        = config.get("lot_ids"),   # None → auto-discover
    )
    print(f"  → {len(boundaries)} lot(s)\n")

    # Sanity-check that lot centres fall inside the bbox
    for i, boundary in enumerate(boundaries):
        lats = [c[0] for c in boundary]
        lngs = [c[1] for c in boundary]
        mid_lat = (min(lats) + max(lats)) / 2
        mid_lng = (min(lngs) + max(lngs)) / 2
        inside = (bbox["south"] < mid_lat < bbox["north"] and
                  bbox["west"]  < mid_lng < bbox["east"])
        print(f"  Lot {i+1} centre ({mid_lat:.6f}, {mid_lng:.6f})  "
              f"{'✓ inside bbox' if inside else '✗ OUTSIDE bbox!'}")
    print()

    # Draw
    overlay  = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ov_draw  = ImageDraw.Draw(overlay)

    total_visible = total_pts = 0
    for boundary in boundaries:
        pixels  = [latlon_to_pixel(la, lo, bbox, w, h) for la, lo in boundary]
        total_pts += len(pixels)
        visible  = [(x, y) for x, y in pixels if 0 <= x <= w and 0 <= y <= h]
        total_visible += len(visible)
        if len(pixels) >= 2:
            ov_draw.polygon(pixels, fill=FILL_COLOR)
            ov_draw.line(pixels + [pixels[0]], fill=OUTLINE_COLOR, width=LINE_WIDTH)

    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    # Red cross at exact center coordinate
    cx, cy = latlon_to_pixel(center_lat, center_lng, bbox, w, h)
    r = 8
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline="#FF0000", width=3)
    draw.line([(cx - 15, cy), (cx + 15, cy)], fill="#FF0000", width=2)
    draw.line([(cx, cy - 15), (cx, cy + 15)], fill="#FF0000", width=2)

    out_path = OUTPUT_DIR / f"overlay_fresh_z{zoom}.jpg"
    img.save(out_path)

    print(f"✓  {total_visible}/{total_pts} vertices visible")
    print(f"   Red cross at image pixel ({cx}, {cy})  — should be (~{w//2}, ~{h//2})")
    print(f"   → {out_path}")


if __name__ == "__main__":
    import sys
    zoom = int(sys.argv[1]) if len(sys.argv) > 1 else 18
    main(zoom)
