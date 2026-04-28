# Fresh Image Approach: Automated Aerial Image Fetching

## Problem with PDF Extraction
- ❌ Uncertain coordinate metadata
- ❌ Yellow center (calculated) ≠ Red center (actual) 
- ❌ Inconsistent zoom levels across images
- ❌ No control over image alignment

## Solution: Fetch Fresh Aerial Images
- ✅ Coordinates from GIS API (ground truth)
- ✅ Zoom calculated from property bounds
- ✅ Perfect center alignment
- ✅ Consistent, repeatable process

## How It Works

### Step 1: Get Property Bounds from GIS API
```python
boundaries = fetch_parcel_boundaries(
    lat=40.900755,
    lng=-74.040144,
    lot_ids=["0223_524_1", "0223_524_2", "0223_524_3"]
)
```
Result: Exact coordinates of all 3 lots

### Step 2: Calculate Optimal Zoom Level
```python
property_width = 63m
property_height = 81m
→ zoom = 18 (for 2400×2400 image)
```

Formula:
```
zoom = log₂(m_per_px_z0 / meters_per_pixel_needed)
```

### Step 3: Fetch Fresh Aerial Image
```
https://maps.googleapis.com/maps/api/staticmap?
  center=40.900755,-74.040144&
  zoom=18&
  size=2400x2400&
  maptype=satellite&
  key=API_KEY
```

Result: Fresh, perfectly centered aerial image with correct zoom

### Step 4: Draw Overlays
Same overlay pipeline, but now:
- ✅ Yellow center = Red center
- ✅ Property outline properly sized
- ✅ All coordinates aligned

## Setup

### 1. Get Google Maps API Key
```
1. Go to: https://cloud.google.com/maps-platform/
2. Create project and enable Static Maps API
3. Create API key
4. Add to .env: GOOGLE_MAPS_API_KEY=your_key_here
```

### 2. Run Fetch Script
```bash
python3 fetch_static_map.py
```

### 3. Use Image in Pipeline
Update main.py to load the fresh image instead of PDF extraction.

## Advantages

| Aspect | PDF Extraction | Fresh Image Fetch |
|--------|---------------|--------------------|
| Center coordinates | Uncertain, may drift | Exact, verified from API |
| Zoom level | Fixed buffer, inconsistent | Calculated from bounds |
| Yellow ↔ Red alignment | Often misaligned | Perfect alignment |
| Process repeatability | Dependent on PDF | Automatic, consistent |
| Future updates | Need new PDF | Just re-run script |

## Cost

- Google Static Maps: $7/1000 requests (free tier: 25k/month)
- For most projects: negligible cost
- One-time setup, reusable for all future images

## Next Steps

1. Get Google Maps API key
2. Add to .env
3. Run `python3 fetch_static_map.py`
4. Integrate fresh image into overlay pipeline
5. Update property_config.json with new image path
