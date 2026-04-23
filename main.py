"""
Main pipeline: PDF → extracted images → parcel boundaries → overlaid images.

Boundary detection order:
  1. Claude vision  — AI reads each image and traces lot lines directly
  2. GIS (NJGIN)    — fallback if vision is unavailable or low-confidence

Usage:
  python3 main.py                              # uses property_config.json
  python3 main.py path/to/property_config.json
  python3 main.py --no-vision                  # skip vision, use GIS only
"""

import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

from extract_pages import extract_pages, load_config
from fetch_parcel  import fetch_parcel_boundaries
from overlay       import draw_overlay

BASE_DIR = Path(__file__).parent
OUT_DIR  = BASE_DIR / "output" / "overlaid"


def _get_boundaries_for_page(
    page:           dict,
    config:         dict,
    gis_boundaries: list,
    use_vision:     bool,
) -> list:
    """
    Returns the boundary list to use for a single page.
    Tries vision first; falls back to GIS if vision fails or is low-confidence.
    """
    if not use_vision:
        return gis_boundaries

    try:
        from vision_detect import detect_boundaries_vision
        result = detect_boundaries_vision(
            image_path = page["image_path"],
            address    = config["address"],
            year       = page["year"],
            lat        = page["lat"],
            lng        = page["lng"],
            buffer_m   = page["buffer_m"],
        )
        if result["confidence"] in ("high", "medium") and result["latlon_boundaries"]:
            print(f"  [Vision ✓] year={page['year']}  "
                  f"confidence={result['confidence']}  "
                  f"parcels={len(result['latlon_boundaries'])}")
            return result["latlon_boundaries"]
        else:
            print(f"  [Vision ✗] year={page['year']}  "
                  f"confidence={result['confidence']} — falling back to GIS")
    except RuntimeError as e:
        # API key missing — disable vision for rest of run
        print(f"  [Vision disabled] {e}")
        return gis_boundaries
    except Exception as e:
        print(f"  [Vision error] year={page['year']}: {e} — falling back to GIS")

    return gis_boundaries


def main(config_path: Path = BASE_DIR / "property_config.json", use_vision: bool = True):
    config = load_config(config_path)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Step 1 — extract images and metadata from PDF
    print("=" * 60)
    print("STEP 1: Extracting pages from PDF")
    print("=" * 60)
    pages = extract_pages(config_path=config_path)
    print(f"\n→ {len(pages)} aerial pages extracted\n")

    # Step 2 — fetch GIS boundaries as ground-truth fallback
    print("=" * 60)
    print("STEP 2: Fetching GIS parcel boundaries (fallback)")
    print("=" * 60)
    ref = next(
        (p for p in reversed(pages) if p["lat"] != config["center_lat"]),
        pages[-1],
    )
    gis_boundaries = fetch_parcel_boundaries(
        lat            = ref["lat"],
        lng            = ref["lng"],
        radius_m       = config.get("parcel_radius_m", 60),
        address_filter = config.get("address", ""),
    )
    print(f"\n→ {len(gis_boundaries)} GIS parcel(s) as fallback\n")

    # Step 3 — draw overlays (vision per-image, GIS as fallback)
    mode = "Vision + GIS fallback" if use_vision else "GIS only"
    print("=" * 60)
    print(f"STEP 3: Drawing overlays  [{mode}]")
    print("=" * 60)

    def _overlay_one(page: dict) -> Path:
        boundaries = _get_boundaries_for_page(page, config, gis_boundaries, use_vision)
        out_path   = OUT_DIR / f"overlay_{page['year']}_page{page['page_num']:02d}.jpg"
        return draw_overlay(
            image_path = page["image_path"],
            boundaries = boundaries,
            lat        = page["lat"],
            lng        = page["lng"],
            buffer_m   = page["buffer_m"],
            year       = page["year"],
            out_path   = out_path,
        )

    # Vision calls are I/O-bound (API round-trips) — run in parallel
    results = []
    with ThreadPoolExecutor(max_workers=min(len(pages), 6)) as pool:
        futures = {pool.submit(_overlay_one, p): p for p in pages}
        for fut in as_completed(futures):
            try:
                results.append(fut.result())
            except Exception as e:
                print(f"  [!] overlay error: {e}")

    print(f"\n{'=' * 60}")
    print(f"Done — {len(results)} overlaid images → {OUT_DIR}")
    print("=" * 60)


if __name__ == "__main__":
    args       = sys.argv[1:]
    no_vision  = "--no-vision" in args
    cfg_args   = [a for a in args if not a.startswith("--")]
    cfg        = Path(cfg_args[0]) if cfg_args else BASE_DIR / "property_config.json"
    main(cfg, use_vision=not no_vision)
