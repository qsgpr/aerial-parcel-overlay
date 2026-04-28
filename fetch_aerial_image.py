"""
Fetch aerial images from Google Maps using Playwright with controlled zoom level.
This ensures perfect alignment with parcel data.
"""

import math
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).parent
OUTPUT_DIR = BASE_DIR / "output" / "aerial_screenshots"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def calculate_zoom_level(
    property_width_m: float,
    property_height_m: float,
    viewport_width: int = 2400,
    viewport_height: int = 2400,
    margin_percent: float = 0.2,  # 20% margin on all sides
) -> int:
    """
    Calculate zoom level needed to fit property in viewport with margin.

    Google Maps zoom levels:
    - zoom 0: entire world
    - zoom 13: city district (~1.2 km per 256 px)
    - zoom 18: street level (~4.8 meters per 256 px)
    - zoom 20: building detail (~1.2 meters per 256 px)
    - zoom 21: very detailed (~0.6 meters per 256 px)
    """
    # Available space in viewport (accounting for margin)
    available_width = viewport_width * (1 - 2 * margin_percent)
    available_height = viewport_height * (1 - 2 * margin_percent)

    # Largest dimension determines zoom
    property_size_max = max(property_width_m, property_height_m)

    # At zoom level z, meters per pixel ≈ 40075000 / (256 * 2^z) * cos(lat)
    # For our latitude (40.9°N), cos(lat) ≈ 0.76
    # So: meters_per_pixel = 40075000 * 0.76 / (256 * 2^z) ≈ 119140 / 2^z

    # We want: property_size_max / available_size = meters_per_pixel
    # So: zoom = log2(119140 * available_size / property_size_max)

    available_size = min(available_width, available_height)

    lat = 40.9  # approximate latitude
    earth_circumference = 40075000
    cos_lat = math.cos(math.radians(lat))

    # meters per pixel at zoom 0
    m_per_px_z0 = earth_circumference * cos_lat / 256

    # We want N pixels to show property_size_max meters
    pixels_needed = available_size
    meters_per_pixel_needed = property_size_max / pixels_needed

    # meters_per_pixel = m_per_px_z0 / 2^z
    # So: 2^z = m_per_px_z0 / meters_per_pixel_needed
    # z = log2(m_per_px_z0 / meters_per_pixel_needed)

    zoom = math.log2(m_per_px_z0 / meters_per_pixel_needed)
    zoom = max(0, min(21, round(zoom)))  # Clamp to 0-21

    return zoom


def fetch_google_maps_screenshot(
    lat: float,
    lng: float,
    zoom: int,
    output_path: Path,
    width: int = 2400,
    height: int = 2400,
) -> Path:
    """
    Fetch aerial image from Google Maps using Playwright.

    Args:
        lat, lng: Center coordinates
        zoom: Zoom level (0-21)
        output_path: Where to save screenshot
        width, height: Viewport size
    """
    print(f"Fetching aerial image: ({lat:.6f}, {lng:.6f}) zoom={zoom}")

    url = f"https://maps.google.com/?layer=c&cbll={lat},{lng}&zoom={zoom}"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": width, "height": height})
        page = context.new_page()

        try:
            # Load Google Maps
            page.goto(url, wait_until="networkidle", timeout=30000)

            # Wait for map to render
            page.wait_for_timeout(3000)

            # Take screenshot
            page.screenshot(path=str(output_path))

            print(f"  → Screenshot saved: {output_path}")

        except Exception as e:
            print(f"  [!] Error: {e}")
            raise
        finally:
            browser.close()

    return output_path


def main():
    """
    Example: Fetch aerial image for the property.
    """
    from fetch_parcel import fetch_parcel_boundaries

    # Property coordinates (from footer/API)
    center_lat = 40.900755
    center_lng = -74.040144

    print("Fetching parcel boundaries...\n")

    # Get property bounds
    boundaries = fetch_parcel_boundaries(
        lat=center_lat,
        lng=center_lng,
        radius_m=80,
        lot_ids=["0223_524_1", "0223_524_2", "0223_524_3"],
    )

    # Calculate property bounds
    all_coords = []
    for boundary in boundaries:
        all_coords.extend(boundary)

    lats = [c[0] for c in all_coords]
    lngs = [c[1] for c in all_coords]

    min_lat, max_lat = min(lats), max(lats)
    min_lng, max_lng = min(lngs), max(lngs)

    # Convert to meters
    from overlay import METRES_PER_DEG_LAT, metres_per_deg_lon

    center_lat_prop = (min_lat + max_lat) / 2
    property_height_m = (max_lat - min_lat) * METRES_PER_DEG_LAT
    property_width_m = (max_lng - min_lng) * metres_per_deg_lon(center_lat_prop)

    print(f"Property bounds: ~{property_width_m:.0f}m × {property_height_m:.0f}m\n")

    # Calculate optimal zoom
    zoom = calculate_zoom_level(property_width_m, property_height_m)
    print(f"Calculated zoom level: {zoom}\n")

    # Fetch screenshot
    output_path = OUTPUT_DIR / "property_aerial_2024.png"
    fetch_google_maps_screenshot(
        lat=center_lat,
        lng=center_lng,
        zoom=zoom,
        output_path=output_path,
    )

    print(f"\nDone! Image saved to {output_path}")
    print(f"To use this image, update main.py to load from {output_path}")


if __name__ == "__main__":
    main()
