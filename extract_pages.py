"""
Reads the aerial PDF and extracts:
  - Each aerial image as a PNG in output/images/
  - Metadata (year, centre coords, buffer) for every page

All property-specific constants come from property_config.json so that
running against a different property only requires changing that one file.
"""

import re
import io
import json
import fitz       # PyMuPDF
from pathlib import Path
from typing import Optional
from PIL import Image

BASE_DIR    = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "property_config.json"
OUT_DIR     = BASE_DIR / "output" / "images"

RE_YEAR   = re.compile(r"Year:\s*(\d{4})")
RE_BUFFER = re.compile(r"Buffer:\s*(\d+)m")
RE_COORDS = re.compile(r"Coordinates:\s*([\d\.\-]+),\s*([\d\.\-]+)")


def load_config(config_path: Path = CONFIG_PATH) -> dict:
    return json.loads(config_path.read_text())


def extract_pages(
    pdf_path:    Optional[Path] = None,
    config_path: Path           = CONFIG_PATH,
) -> list[dict]:
    """
    Returns a list of dicts, one per aerial page:
      { page_num, year, lat, lng, buffer_m, image_path, img_width, img_height }
    """
    config = load_config(config_path)

    fallback_lat    = config["center_lat"]
    fallback_lng    = config["center_lng"]
    fallback_buffer = config["buffer_m"]
    page_year_map   = {int(k): v for k, v in config["page_year_map"].items()}

    if pdf_path is None:
        pdf_path = BASE_DIR / config["pdf_file"]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    doc   = fitz.open(str(pdf_path))
    pages = []

    # Aerial pages start at page 3 (index 2) — skip cover and summary
    aerial_start = min(page_year_map.keys())

    for page_num in range(aerial_start, len(doc) + 1):
        page = doc[page_num - 1]
        text = page.get_text()

        year_m   = RE_YEAR.search(text)
        buffer_m = RE_BUFFER.search(text)
        coords_m = RE_COORDS.search(text)

        year     = int(year_m.group(1))     if year_m   else page_year_map.get(page_num)
        buf      = int(buffer_m.group(1))   if buffer_m else fallback_buffer
        lat      = float(coords_m.group(1)) if coords_m else fallback_lat
        lng      = float(coords_m.group(2)) if coords_m else fallback_lng

        img_list = page.get_images(full=True)
        if not img_list:
            print(f"  [!] page {page_num}: no embedded image — skipping")
            continue

        xref      = img_list[0][0]
        base_img  = doc.extract_image(xref)
        pil_img   = Image.open(io.BytesIO(base_img["image"])).convert("RGB")
        img_path  = OUT_DIR / f"page_{page_num:02d}_{year}.png"
        pil_img.save(img_path)

        pages.append({
            "page_num":   page_num,
            "year":       year,
            "lat":        lat,
            "lng":        lng,
            "buffer_m":   buf,
            "image_path": img_path,
            "img_width":  pil_img.width,
            "img_height": pil_img.height,
        })
        print(f"  page {page_num:2d}  year={year}  "
              f"({lat:.5f}, {lng:.5f})  buf={buf}m  "
              f"{pil_img.width}×{pil_img.height}  → {img_path.name}")

    doc.close()
    return pages


if __name__ == "__main__":
    print("Extracting pages …")
    result = extract_pages()
    print(f"\nDone — {len(result)} aerial pages extracted.")
