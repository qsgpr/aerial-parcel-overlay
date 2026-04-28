# Aerial Parcel Overlay Pipeline

Fetches a fresh satellite image from Google Maps, centered on a property's verified coordinates, and draws the exact GIS parcel boundaries on top of it — properly scaled and aligned every time.

---

## How It Works

The pipeline runs in three stages:

```
GIS API  →  Google Maps  →  Overlay
(lot boundaries)   (satellite image)   (final image)
```

### Stage 1 — Discover & Fetch Parcel Boundaries (`fetch_parcel.py`)
Automatically discovers how many lots a property has, then returns their boundary polygons.

**Discovery algorithm** (`discover_lot_ids`):
1. Query NJGIN at the property coordinates — returns every parcel within the radius
2. Find the **primary lot** whose `PROP_LOC` matches the address keyword
3. In the same block, find every lot that has **no address of its own** (subordinate lots)
4. BFS adjacency check — a candidate lot is only accepted if it physically touches (any vertex within 2 m) an already-accepted lot

This correctly handles the common NJ pattern where one address spans several lots:
- `0223_524_1` — "20 TEMPLE AVE" → primary lot ✓
- `0223_524_2` — no address, adjacent to lot 1 → included ✓
- `0223_524_3` — no address, adjacent to lot 2 → included ✓
- `0223_524_4` — "22 TEMPLE AVE" → different property, excluded ✓
- `0223_524_5` — no address, not adjacent → excluded ✓

If `lot_ids` is present in `property_config.json` it is used directly (explicit override). Otherwise auto-discovery runs from the address.

### Stage 2 — Fetch Satellite Image (`fetch_static_map.py`)
Calls the Google Static Maps API with:
- The verified center coordinates (from the image footer / red cross)
- A zoom level calculated automatically from the property's bounding box
- `maptype=satellite` for aerial imagery

The zoom formula ensures the property fills roughly 20–40% of the image with context around it:
```
m_per_px  = 2π·R / (256 · 2^zoom)
zoom      = log2(m_per_px_z0 / (property_size / available_pixels))
```

### Stage 3 — Draw Overlay (`overlay_fresh_image.py`)
Maps parcel coordinates onto image pixels using the **exact Web Mercator bounding box** derived from the image center + zoom level:

```
m_per_px  = 2π·R / (256 · 2^zoom)        # Mercator metres per pixel
x_c, y_c  = centre in Mercator metres
west/east  = x_c ± (width/2)  · m_per_px → convert to degrees
north/south = y_c ± (height/2) · m_per_px → inverse Mercator to degrees
```

The parcel vertices are then mapped to pixels with:
- **X** — linear interpolation in longitude (correct for Web Mercator)
- **Y** — Mercator log-tan interpolation in latitude (matches tile projection)

---

## Setup

### 1. Install dependencies

```bash
pip install pillow requests pymupdf
```

### 2. Configure API keys in `.env`

```
GOOGLE_MAPS_API_KEY=your_key_here
REGRID_TOKEN=your_token_here        # optional, NJGIN is the free fallback
```

Get a Google Maps key at https://cloud.google.com/maps-platform/ and enable the **Static Maps API**.

### 3. Configure the property in `property_config.json`

```json
{
  "address": "20 Temple Avenue, Hackensack, New Jersey 07601",
  "center_lat": 40.900803,
  "center_lng": -74.040131,
  "lot_ids": ["0223_524_1", "0223_524_2", "0223_524_3"],
  "footer_coordinates": {
    "2023": [40.900755, -74.040144]
  },
  "parcel_radius_m": 80,
  "zoom_margin_m": 15
}
```

| Field | Description |
|---|---|
| `lot_ids` | *(optional)* PAMS PIN identifiers — omit to auto-discover |
| `footer_coordinates` | Verified center per year — the "red cross" in the PDF images |
| `parcel_radius_m` | Search radius when querying the GIS API |
| `zoom_margin_m` | Metres of context around property (15 = tight, 50 = wide) |

---

## Running

### Fresh satellite image + overlay (recommended)

```bash
# Step 1: fetch satellite image
python3 fetch_static_map.py

# Step 2: draw parcel boundaries on it
python3 overlay_fresh_image.py 18      # zoom 17–19 available
```

Output: `output/overlaid/overlay_fresh_z18.jpg`

### PDF extraction pipeline (legacy)

```bash
python3 main.py
```

Extracts the latest aerial page from `labeled_aerials.pdf`, fetches parcel boundaries, and writes a single overlay image.

Output: `output/overlaid/overlay_2023_page21.jpg`

---

## File Structure

```
├── fetch_static_map.py      # Fetch fresh satellite image from Google Maps
├── overlay_fresh_image.py   # Draw parcel overlay on a fresh satellite image
├── fetch_parcel.py          # Query GIS API for parcel boundaries by lot ID
├── overlay.py               # Core coordinate math (Web Mercator projection)
├── main.py                  # Legacy PDF pipeline (latest image only)
├── extract_pages.py         # Extract images and metadata from PDF
├── vision_detect.py         # Unused — kept for reference
├── property_config.json     # Property-specific configuration
├── .env                     # API keys (not committed)
└── output/
    ├── aerial_screenshots/  # Raw images from Google Maps
    ├── overlaid/            # Final overlaid images
    └── images/              # Frames extracted from PDF
```

---

## Key Design Decisions

### Why fetch fresh images instead of using PDF frames?
PDF-extracted images have uncertain and sometimes wrong coordinate metadata. The footer coordinates differ from the configured center by a few metres — enough to visibly misalign the overlay at high zoom. Fetching directly from Google Maps with known coordinates eliminates that ambiguity.

### Why filter by PAMS PIN instead of street address?
This property spans three lots (`0223_524_1/2/3`) sharing one address. Filtering by street keyword (`TEMPLE`) returned five parcels including neighbours. Filtering by exact PAMS PIN returns exactly the right three.

### Why Web Mercator for the bounding box?
Google Maps tiles are rendered in Web Mercator (EPSG:3857). The bounding box must be computed in that coordinate system — using linear lat/lng gives a systematic error that grows with the distance from the equator. At 40.9°N the error is small but noticeable at zoom 18+.

---

## Output Examples

| File | Description |
|---|---|
| `overlay_fresh_z18.jpg` | Satellite + parcel outlines, zoom 18 (288m coverage) |
| `overlay_fresh_z17.jpg` | Wider view, zoom 17 (576m coverage) |
| `overlay_2023_page21.jpg` | PDF pipeline output, year 2023 |
| `overlay_2012_page15.jpg` | PDF pipeline output, year 2012 |

---

## Adjusting Zoom

```bash
python3 overlay_fresh_image.py 17   # wider — shows more neighbourhood
python3 overlay_fresh_image.py 18   # default — property + street context
python3 overlay_fresh_image.py 19   # tighter — building detail
```

To fetch a different zoom level from Google Maps first:

```bash
# Edit fetch_static_map.py → margin_percent to control zoom, then:
python3 fetch_static_map.py
```
