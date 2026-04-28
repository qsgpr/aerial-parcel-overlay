# Grid Overlay Standardization Guide

## Problem
Different aerial images have different zoom levels, making it difficult to ensure consistent property grid alignment.

## Solution
Use a **three-part standardized approach**:

### 1. Use Image Footer Coordinates (Authoritative Center)
Each aerial image has coordinates marked in the footer (red cross on the image). These are the **true center point** where the image was captured from.

- **2023 NAIP images**: Footer coordinates are visible and accurate
- **Store in config**: `footer_coordinates` maps year → [lat, lng]
- **Priority**: Always use footer coordinates when available

### 2. Standardized Zoom Level (Property-Based Bounds)
Instead of fixed buffers, calculate zoom based on actual property boundaries:

```
Bounding box = actual_lot_bounds + 50m_margin
```

**Advantages:**
- Works consistently across all resolutions (680×680 to 2400×2587)
- Focuses on the actual property, not arbitrary buffers
- Scales proportionally with lot size

**Current setup:**
- Margin: 50m on all sides
- Lot IDs: 0223_524_1, 0223_524_2, 0223_524_3
- Coverage: ~163m × 181m (varies by property)

### 3. Coordinate Extraction for Legacy Images
For images without clear footer metadata, extract coordinates via OCR:

```python
# Example: Extract from image footer
python extract_footer_coords.py
```

This identifies where coordinates appear in footer text and updates `property_config.json`.

## Configuration

```json
{
  "footer_coordinates": {
    "2023": [40.900755, -74.040144],
    "2012": null
  },
  "zoom_strategy": "property_bounds",
  "zoom_margin_m": 50
}
```

## Implementation Checklist

- ✅ Extract footer coordinates for each year
- ✅ Store in `property_config.json`
- ✅ Use dynamic bounds based on actual lot coordinates
- ✅ Apply consistent margin (50m default)
- ✅ Works across different image resolutions

## Verification

Run the pipeline to generate overlays:
```bash
python3 main.py
```

Check that:
1. ✅ Red cross (footer coordinate) is at image center
2. ✅ Property boundaries align with visible features
3. ✅ Consistent zoom level across all images
4. ✅ All lot vertices are visible and accurate

## Future Improvements

- Automated OCR extraction for footer coordinates
- Dynamic margin calculation based on lot size
- Resolution-aware rendering adjustments
