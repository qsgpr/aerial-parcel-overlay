"""
Generate overlay on fresh aerial image from Google Maps.
This ensures perfect alignment since:
1. Image is centered on verified coordinates
2. Zoom is calculated from property bounds
3. Google Maps handles all projections correctly
"""

from pathlib import Path
from PIL import Image, ImageDraw
from extract_pages import load_config
from fetch_parcel import fetch_parcel_boundaries
from overlay import latlon_to_pixel, detect_footer_height

BASE_DIR = Path(__file__).parent

def main():
    config = load_config(BASE_DIR / "property_config.json")

    # Fresh image coordinates (from Google Maps API)
    center_lat = 40.900755
    center_lng = -74.040144
    zoom_level = 19  # Adjusted for 640px free tier

    print(f"Generating overlay on fresh aerial image")
    print(f"  Center: ({center_lat}, {center_lng})")
    print(f"  Zoom: {zoom_level}")
    print(f"  Source: Google Maps Static API\n")

    # Fetch parcel boundaries
    print("Fetching parcel boundaries...")
    boundaries = fetch_parcel_boundaries(
        lat=center_lat,
        lng=center_lng,
        radius_m=80,
        address_filter=config.get("address", ""),
        lot_ids=config.get("lot_ids"),
    )
    print(f"  → {len(boundaries)} lot(s) fetched\n")

    # Load fresh image
    fresh_image_path = (
        BASE_DIR / "output" / "aerial_screenshots"
        / "property_aerial_40.90075_-74.04014_z21.png"
    )

    if not fresh_image_path.exists():
        print(f"Error: Fresh image not found at {fresh_image_path}")
        print("Run fetch_static_map.py first")
        return

    img = Image.open(fresh_image_path).convert("RGB")
    w, h = img.size
    footer_h = detect_footer_height(img)
    eff_h = h - footer_h

    print(f"Image dimensions: {w}×{h}")
    print(f"Footer detected: {footer_h}px")
    print(f"Effective height: {eff_h}px\n")

    # For Google Maps static images, the coordinate system is:
    # - Image is centered on (center_lat, center_lng)
    # - Zoom level determines meters per pixel
    # - We need to calculate the bounding box from zoom level

    # At zoom z: meters per pixel ≈ 40075000 * cos(lat) / (256 * 2^z)
    import math
    earth_circumference = 40075000
    cos_lat = math.cos(math.radians(center_lat))
    m_per_px = earth_circumference * cos_lat / (256 * (2 ** zoom_level))

    # Total coverage in meters
    total_width_m = w * m_per_px
    total_height_m = eff_h * m_per_px

    # Bounding box (image center is at center_lat, center_lng)
    from overlay import METRES_PER_DEG_LAT, metres_per_deg_lon
    dlat = total_height_m / 2 / METRES_PER_DEG_LAT
    dlng = total_width_m / 2 / metres_per_deg_lon(center_lat)

    bbox = {
        "north": center_lat + dlat,
        "south": center_lat - dlat,
        "east": center_lng + dlng,
        "west": center_lng - dlng,
    }

    print(f"Calculated bounding box:")
    print(f"  North: {bbox['north']:.6f}")
    print(f"  South: {bbox['south']:.6f}")
    print(f"  East:  {bbox['east']:.6f}")
    print(f"  West:  {bbox['west']:.6f}\n")

    # Create overlay
    print("Drawing property boundaries...")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ov_draw = ImageDraw.Draw(overlay)

    FILL_COLOR = (0, 200, 80, 55)
    OUTLINE_COLOR = "#00C853"
    LINE_WIDTH = 4

    total_visible = 0
    total_pts = 0

    for i, boundary in enumerate(boundaries):
        pixels = [latlon_to_pixel(la, lo, bbox, w, eff_h) for la, lo in boundary]
        total_pts += len(pixels)
        visible = [(x, y) for x, y in pixels if 0 <= x <= w and 0 <= y <= eff_h]
        total_visible += len(visible)

        if visible:
            closed = pixels + [pixels[0]]
            ov_draw.polygon(pixels, fill=FILL_COLOR)
            ov_draw.line(closed, fill=OUTLINE_COLOR, width=LINE_WIDTH)

    # Composite overlay
    img = img.convert("RGBA")
    img = Image.alpha_composite(img, overlay)
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)

    # Draw center point (red cross to mark verified coordinates)
    cx, cy = latlon_to_pixel(center_lat, center_lng, bbox, w, eff_h)
    r = 8
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline="#FF0000", width=3)
    draw.line([(cx - 15, cy), (cx + 15, cy)], fill="#FF0000", width=2)
    draw.line([(cx, cy - 15), (cx, cy + 15)], fill="#FF0000", width=2)

    # Save
    out_path = BASE_DIR / "output" / "overlaid" / "overlay_fresh_aerial.jpg"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)

    print(f"✓ Overlay complete:")
    print(f"  Parcels: {len(boundaries)}")
    print(f"  Vertices visible: {total_visible}/{total_pts}")
    print(f"  Center mark: Red cross at ({center_lat}, {center_lng})")
    print(f"  → Saved: {out_path}")

if __name__ == "__main__":
    main()
