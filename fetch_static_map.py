"""
Fetch aerial images from Google Static Maps API with controlled zoom.
No browser automation needed - pure REST API calls.

Requires: GOOGLE_MAPS_API_KEY in .env file
Get one from: https://cloud.google.com/maps-platform/
"""

import os
import math
import requests
from pathlib import Path

BASE_DIR = Path(__file__).parent
OUTPUT_DIR = BASE_DIR / "output" / "aerial_screenshots"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def get_google_maps_key() -> str:
    """Load Google Maps API key from .env"""
    key = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    if not key:
        env_path = BASE_DIR / ".env"
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                if line.startswith("GOOGLE_MAPS_API_KEY="):
                    key = line.split("=", 1)[1].strip()
                    break
    if not key:
        raise RuntimeError(
            "GOOGLE_MAPS_API_KEY not found. Add it to .env:\n"
            "  GOOGLE_MAPS_API_KEY=your_api_key_here\n"
            "Get a key at: https://cloud.google.com/maps-platform/"
        )
    return key


def calculate_zoom_level(
    property_width_m: float,
    property_height_m: float,
    image_size: int = 640,
    margin_percent: float = 0.40,  # Increased from 0.15 for more context
) -> int:
    """
    Calculate zoom level for Google Static Maps.
    Higher zoom = more detail, smaller area coverage.
    margin_percent: More space around property = lower zoom = more context
    """
    # Available space for property (accounting for margin)
    available_size = image_size * (1 - 2 * margin_percent)

    # Largest dimension determines zoom
    property_size_max = max(property_width_m, property_height_m)

    # At zoom z: meters_per_pixel ≈ 40075000 * cos(lat) / (256 * 2^z)
    lat = 40.9
    earth_circumference = 40075000
    cos_lat = math.cos(math.radians(lat))
    m_per_px_z0 = earth_circumference * cos_lat / 256

    # Solve for zoom: available_size * meters_per_pixel = property_size_max
    meters_per_pixel_needed = property_size_max / available_size
    zoom = math.log2(m_per_px_z0 / meters_per_pixel_needed)
    zoom = max(0, min(21, round(zoom)))

    return zoom


def fetch_static_map(
    lat: float,
    lng: float,
    zoom: int,
    output_path: Path,
    size: int = 2400,
) -> Path:
    """
    Fetch aerial image from Google Static Maps API.

    Args:
        lat, lng: Center coordinates
        zoom: Zoom level (0-21)
        output_path: Where to save image
        size: Image size in pixels (limited to 640 for free tier, 2400 for premium)
    """
    api_key = get_google_maps_key()

    # Google Static Maps API endpoint
    # Note: satellite=true gives aerial imagery
    url = (
        f"https://maps.googleapis.com/maps/api/staticmap?"
        f"center={lat},{lng}&"
        f"zoom={zoom}&"
        f"size={size}x{size}&"
        f"maptype=satellite&"
        f"key={api_key}"
    )

    print(f"Fetching aerial image: ({lat:.6f}, {lng:.6f}) zoom={zoom}")
    print(f"  Size: {size}×{size} pixels")
    print(f"  URL: {url[:80]}...")

    response = requests.get(url, timeout=30)

    if response.status_code != 200:
        raise RuntimeError(
            f"Google Maps API error {response.status_code}: {response.text}"
        )

    # Save image
    output_path.write_bytes(response.content)
    print(f"  → Image saved: {output_path}")

    return output_path


def main():
    """
    Fetch aerial image for the property with optimal zoom.
    """
    from fetch_parcel import fetch_parcel_boundaries
    from overlay import METRES_PER_DEG_LAT, metres_per_deg_lon

    # Property center (from image footer/verified coordinates)
    center_lat = 40.900755
    center_lng = -74.040144

    print("Step 1: Fetching parcel boundaries from GIS API...")
    print(f"  Center: ({center_lat:.6f}, {center_lng:.6f})\n")

    # Get property bounds from API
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

    center_lat_prop = (min_lat + max_lat) / 2
    property_height_m = (max_lat - min_lat) * METRES_PER_DEG_LAT
    property_width_m = (max_lng - min_lng) * metres_per_deg_lon(center_lat_prop)

    print(f"Step 2: Calculate optimal zoom level")
    print(f"  Property size: {property_width_m:.0f}m × {property_height_m:.0f}m\n")

    # Calculate zoom (free tier limited to 640px)
    zoom = calculate_zoom_level(property_width_m, property_height_m, image_size=640)

    print(f"Step 3: Fetch aerial image from Google Maps")
    print(f"  Calculated zoom: {zoom}\n")

    # Fetch image (free tier: 640x640 max)
    output_path = OUTPUT_DIR / f"property_aerial_{center_lat:.5f}_{center_lng:.5f}_z{zoom}.png"
    fetch_static_map(
        lat=center_lat,
        lng=center_lng,
        zoom=zoom,
        output_path=output_path,
        size=640,
    )

    print(f"\n✓ Done! Fresh aerial image ready")
    print(f"  Path: {output_path}")
    print(f"  \nNext: Use this image with the overlay pipeline:")
    print(f"  - Image is centered on verified coordinates")
    print(f"  - Zoom level is calculated from parcel data")
    print(f"  - All coordinates are aligned with GIS API")

    return output_path


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        print(f"Error: {e}")
        exit(1)
