"""
Main pipeline: PDF → latest image only → parcel boundaries (GIS) → overlaid image.

Uses GIS boundaries from Regrid/NJGIN APIs for the latest aerial image only.

Usage:
  python3 main.py                              # uses property_config.json
  python3 main.py path/to/property_config.json
"""

import sys
from pathlib import Path

from extract_pages import extract_pages, load_config
from fetch_parcel  import fetch_parcel_boundaries
from overlay       import draw_overlay, compute_bounding_box_from_boundaries

BASE_DIR = Path(__file__).parent
OUT_DIR  = BASE_DIR / "output" / "overlaid"


def main(config_path: Path = BASE_DIR / "property_config.json"):
    config = load_config(config_path)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Step 1 — extract images and metadata from PDF
    print("=" * 60)
    print("STEP 1: Extracting pages from PDF")
    print("=" * 60)
    pages = extract_pages(config_path=config_path)
    print(f"\n→ {len(pages)} aerial pages extracted")

    # Use only the latest (last) image
    latest_page = pages[-1]
    print(f"→ Processing latest image only: year={latest_page['year']}")
    print()

    # Step 2 — fetch GIS boundaries for latest image
    print("=" * 60)
    print("STEP 2: Fetching GIS parcel boundaries")
    print("=" * 60)
    # lot_ids in config = explicit override; omit it to auto-discover
    lot_ids = config.get("lot_ids")
    if lot_ids:
        print(f"  Using {len(lot_ids)} lot ID(s) from config")
    else:
        print("  lot_ids not set — will auto-discover from address")

    gis_boundaries = fetch_parcel_boundaries(
        lat            = latest_page["lat"],
        lng            = latest_page["lng"],
        radius_m       = config.get("parcel_radius_m", 80),
        address_filter = config.get("address", ""),
        lot_ids        = lot_ids,
    )
    print(f"\n→ {len(gis_boundaries)} GIS parcel(s) fetched\n")

    # Step 3 — draw overlay for latest image only
    print("=" * 60)
    print("STEP 3: Drawing overlay for latest image")
    print("=" * 60)

    # Use footer coordinates if available (marked by red cross on image)
    footer_coords = config.get("footer_coordinates", {})
    if str(latest_page["year"]) in footer_coords and footer_coords[str(latest_page["year"])]:
        center_lat, center_lng = footer_coords[str(latest_page["year"])]
        print(f"  Using footer coordinates: ({center_lat:.6f}, {center_lng:.6f})")
    else:
        center_lat, center_lng = latest_page["lat"], latest_page["lng"]
        print(f"  Using page coordinates: ({center_lat:.6f}, {center_lng:.6f})")

    # Use configurable zoom margin for property bounds
    zoom_margin = config.get("zoom_margin_m", 15)

    out_path = OUT_DIR / f"overlay_{latest_page['year']}_page{latest_page['page_num']:02d}.jpg"
    result = draw_overlay(
        image_path = latest_page["image_path"],
        boundaries = gis_boundaries,
        lat        = center_lat,
        lng        = center_lng,
        buffer_m   = latest_page["buffer_m"],
        year       = latest_page["year"],
        out_path   = out_path,
        zoom_margin_m = zoom_margin,
    )

    print(f"\n{'=' * 60}")
    print(f"Done — overlaid image → {OUT_DIR}")
    print("=" * 60)


if __name__ == "__main__":
    cfg_args = [a for a in sys.argv[1:] if not a.startswith("--")]
    cfg      = Path(cfg_args[0]) if cfg_args else BASE_DIR / "property_config.json"
    main(cfg)
