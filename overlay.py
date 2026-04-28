"""
Draws property boundary polygons onto an aerial image.

Coordinate math:
  - Each image has a known centre (lat, lng) and buffer radius in metres.
  - Buffer = distance from centre to each edge of the AERIAL photo only.
  - The embedded image may have a footer bar at the bottom (not geographic) —
    we auto-detect and exclude it from the pixel↔coordinate mapping.
  - Y-axis uses Web Mercator projection (log-tan) because the aerial tiles were
    rendered in Web Mercator; equirectangular would add a systematic N/S drift.
"""

import math
from pathlib import Path
from PIL import Image, ImageDraw

METRES_PER_DEG_LAT = 111_132.0

FILL_COLOR    = (0, 200, 80, 55)    # translucent green  (RGBA)
OUTLINE_COLOR = "#00C853"           # solid green outline
LINE_WIDTH    = 4


# ---------------------------------------------------------------------------
# Projection helpers
# ---------------------------------------------------------------------------

def metres_per_deg_lon(lat_deg: float) -> float:
    return METRES_PER_DEG_LAT * math.cos(math.radians(lat_deg))


def _mercator_y(lat_deg: float) -> float:
    """Web Mercator Y in metres for a given latitude."""
    return math.log(math.tan(math.pi / 4 + math.radians(lat_deg) / 2)) * 6378137.0


def compute_bounding_box(lat: float, lng: float, buffer_m: float) -> dict:
    dlat = buffer_m / METRES_PER_DEG_LAT
    dlng = buffer_m / metres_per_deg_lon(lat)
    return {
        "north": lat + dlat,
        "south": lat - dlat,
        "east":  lng + dlng,
        "west":  lng - dlng,
    }


def compute_bounding_box_from_boundaries(
    boundaries: list[list[tuple[float, float]]],
    margin_m: float = 50,
) -> dict:
    """
    Calculate bounding box from actual parcel boundaries with a margin.
    More accurate than fixed buffer when boundaries are available.
    """
    all_coords = []
    for boundary in boundaries:
        all_coords.extend(boundary)

    if not all_coords:
        raise ValueError("No coordinates in boundaries")

    lats = [c[0] for c in all_coords]
    lngs = [c[1] for c in all_coords]

    min_lat, max_lat = min(lats), max(lats)
    min_lng, max_lng = min(lngs), max(lngs)
    center_lat = (min_lat + max_lat) / 2

    # Add margin
    dlat = margin_m / METRES_PER_DEG_LAT
    dlng = margin_m / metres_per_deg_lon(center_lat)

    return {
        "north": max_lat + dlat,
        "south": min_lat - dlat,
        "east": max_lng + dlng,
        "west": min_lng - dlng,
    }


def latlon_to_pixel(
    lat: float,
    lng: float,
    bbox: dict,
    img_width: int,
    effective_height: int,
) -> tuple[int, int]:
    """
    Map (lat, lng) → (pixel_x, pixel_y).

    X is linear (longitude scales linearly in Web Mercator).
    Y uses Web Mercator log-tan to match how the aerial tiles were rendered.
    """
    # X — linear longitude
    x = (lng - bbox["west"]) / (bbox["east"] - bbox["west"]) * img_width

    # Y — Mercator-corrected latitude
    y_north = _mercator_y(bbox["north"])
    y_south = _mercator_y(bbox["south"])
    y_point = _mercator_y(lat)
    y = (y_north - y_point) / (y_north - y_south) * effective_height

    return int(round(x)), int(round(y))


# ---------------------------------------------------------------------------
# Footer detection
# ---------------------------------------------------------------------------

def detect_footer_height(img: Image.Image) -> int:
    """
    Scan upward from the bottom to find where the footer bar ends.
    The footer is a uniform dark-brown band (source label + logo).
    Returns footer height in pixels (0 if not found).
    """
    w, h = img.size
    sample_xs = list(range(20, w - 20, max(1, w // 60)))

    consecutive = 0
    footer_start = h

    if h < 1500:   # old scanned aerials (680px) have no footer bar
        return 0

    for y in range(h - 1, max(h - 600, 0), -1):
        pixels = [img.getpixel((x, y)) for x in sample_xs]
        avg_r = sum(p[0] for p in pixels) / len(pixels)
        avg_g = sum(p[1] for p in pixels) / len(pixels)
        avg_b = sum(p[2] for p in pixels) / len(pixels)

        is_footer_row = (
            avg_r < 140
            and avg_r > avg_g
            and avg_g > avg_b
            and (avg_r - avg_b) > 15
        )

        if is_footer_row:
            consecutive += 1
            footer_start = y
        else:
            if consecutive >= 20:
                break
            consecutive = 0
            footer_start = h

    return max(0, h - footer_start)


# ---------------------------------------------------------------------------
# Main draw function
# ---------------------------------------------------------------------------

def draw_overlay(
    image_path: Path,
    boundaries: list[list[tuple[float, float]]],
    lat: float,
    lng: float,
    buffer_m: float,
    year: int,
    out_path: Path,
    use_dynamic_bbox: bool = True,
    zoom_margin_m: float = 15,
) -> Path:
    """
    Draw one or more parcel boundary polygons onto an aerial image.

    boundaries : list of polygon rings, each a list of (lat, lng) tuples.
    use_dynamic_bbox : if True, calculate bbox from boundaries; if False, use fixed buffer.
    zoom_margin_m : margin in meters around property bounds when using dynamic bbox.
    """
    img   = Image.open(image_path).convert("RGB")
    w, h  = img.size

    footer_h = detect_footer_height(img)
    eff_h    = h - footer_h

    if use_dynamic_bbox and boundaries:
        bbox = compute_bounding_box_from_boundaries(boundaries, margin_m=zoom_margin_m)
    else:
        bbox = compute_bounding_box(lat, lng, buffer_m)

    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ov_draw = ImageDraw.Draw(overlay)

    total_visible = 0
    total_pts     = 0

    for boundary in boundaries:
        pixels = [latlon_to_pixel(la, lo, bbox, w, eff_h) for la, lo in boundary]
        total_pts += len(pixels)
        visible    = [(x, y) for x, y in pixels if 0 <= x <= w and 0 <= y <= eff_h]
        total_visible += len(visible)

        if not visible:
            continue

        closed = pixels + [pixels[0]]
        ov_draw.polygon(pixels, fill=FILL_COLOR)
        ov_draw.line(closed, fill=OUTLINE_COLOR, width=LINE_WIDTH)

    img  = img.convert("RGBA")
    img  = Image.alpha_composite(img, overlay)
    img  = img.convert("RGB")
    draw = ImageDraw.Draw(img)

    # Year label
    draw.rectangle([8, 8, 130, 30], fill=(0, 0, 0, 200))
    draw.text((12, 10), f"Year: {year}", fill="white")

    # Centre dot
    cx, cy = latlon_to_pixel(lat, lng, bbox, w, eff_h)
    r = 6
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline="#FFD600", width=2)

    img.save(out_path)
    n = len(boundaries)
    print(f"  {year}: {n} parcel(s)  {total_visible}/{total_pts} pts visible  "
          f"footer={footer_h}px  eff_h={eff_h}  → {out_path.name}")
    return out_path
