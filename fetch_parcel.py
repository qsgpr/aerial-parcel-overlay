"""
Fetches parcel boundaries near a lat/lng point, optionally filtered to a
specific street so adjacent roads and unrelated blocks are excluded.

Public API:
  fetch_parcel_boundaries(lat, lng, radius_m, address_filter)
    → list of boundary polygons, each a list of (lat, lng) tuples

Sources (tried in order):
  1. Regrid API v2  (token from .env)
  2. NJ OGIS ArcGIS REST service (fallback)
"""

import os
import math
import json
import requests
from pathlib import Path
from typing import Optional

REGRID_URL = "https://app.regrid.com/api/v2/parcels/point"
NJGIN_URL  = (
    "https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services"
    "/Parcels_Composite_NJ_WM/FeatureServer/0/query"
)

# Internal record returned by each source before filtering
# {"coords": [(lat, lng), ...], "address": str}
_ParcelRecord = dict


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_token() -> str:
    token = os.environ.get("REGRID_TOKEN", "")
    if not token:
        env_path = Path(__file__).parent / ".env"
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                if line.startswith("REGRID_TOKEN="):
                    token = line.split("=", 1)[1].strip()
    return token


def _geojson_to_latlon(geometry: dict) -> list[tuple[float, float]]:
    gtype  = geometry.get("type", "")
    coords = geometry.get("coordinates", [])
    if gtype == "Polygon":
        outer = coords[0]
    elif gtype == "MultiPolygon":
        outer = max((p[0] for p in coords), key=len)
    else:
        return []
    return [(pt[1], pt[0]) for pt in outer]


def _wgs84_to_webmercator(lat: float, lng: float) -> tuple[float, float]:
    R = 6378137.0
    x = math.radians(lng) * R
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R
    return x, y


def _street_keyword(address: str) -> str:
    """
    Extract the dominant street-name token from a full address.
    '20 Temple Avenue' → 'TEMPLE'
    """
    skip = {"N", "S", "E", "W", "NE", "NW", "SE", "SW",
            "NORTH", "SOUTH", "EAST", "WEST"}
    for token in address.upper().split():
        if token.isdigit():
            continue
        if token in skip:
            continue
        return token
    return ""


# ---------------------------------------------------------------------------
# Regrid (primary)
# ---------------------------------------------------------------------------

def _fetch_via_regrid(lat: float, lng: float, radius_m: int) -> list[_ParcelRecord]:
    token = _load_token()
    if not token:
        raise RuntimeError("REGRID_TOKEN not set — add it to .env")

    params = {
        "lat":             lat,
        "lon":             lng,
        "token":           token,
        "return_geometry": "true",
        "limit":           10,
        "radius":          radius_m,
    }

    print(f"  [Regrid] querying radius={radius_m}m …")
    r = requests.get(REGRID_URL, params=params, timeout=15)
    r.raise_for_status()
    data = r.json()

    features = data.get("parcels", {}).get("features", [])
    if not features:
        raise ValueError(f"Regrid: no parcels within {radius_m}m of ({lat}, {lng})")

    records = []
    for feat in features:
        props   = feat.get("properties", {}).get("fields", {})
        address = (props.get("address") or "").upper()
        coords  = _geojson_to_latlon(feat.get("geometry", {}))
        if coords:
            records.append({"coords": coords, "address": address})

    return records


# ---------------------------------------------------------------------------
# NJ OGIS ArcGIS (fallback)
# ---------------------------------------------------------------------------

def _fetch_via_njgin(lat: float, lng: float, radius_m: int) -> list[_ParcelRecord]:
    x, y = _wgs84_to_webmercator(lat, lng)
    params = {
        "geometry":       json.dumps({"x": x, "y": y}),
        "geometryType":   "esriGeometryPoint",
        "inSR":           "3857",
        "distance":       radius_m,
        "units":          "esriSRUnit_Meter",
        "spatialRel":     "esriSpatialRelIntersects",
        "outFields":      "PROP_LOC,OWNER_NAME,COUNTY,PAMS_PIN",
        "returnGeometry": "true",
        "outSR":          "4326",
        "f":              "json",
    }

    print(f"  [NJGIN] querying radius={radius_m}m …")
    r = requests.get(NJGIN_URL, params=params, timeout=15)
    r.raise_for_status()
    data = r.json()

    if "error" in data:
        raise ValueError(f"NJGIN error: {data['error']}")

    features = data.get("features", [])
    if not features:
        raise ValueError(f"NJGIN: no parcels within {radius_m}m of ({lat}, {lng})")

    records = []
    for feat in features:
        rings   = feat["geometry"].get("rings", [])
        props   = feat.get("attributes", {})
        address = (props.get("PROP_LOC") or "").upper()
        pams_pin = (props.get("PAMS_PIN") or "").strip()
        if rings:
            coords = [(pt[1], pt[0]) for pt in rings[0]]
            records.append({"coords": coords, "address": address, "pams_pin": pams_pin})

    return records


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_parcel_boundaries(
    lat:            float,
    lng:            float,
    radius_m:       int = 60,
    address_filter: str = "",
    lot_ids:        Optional[list[str]] = None,
) -> list[list[tuple[float, float]]]:
    """
    Returns parcel boundary polygons near (lat, lng).

    address_filter: full address string like "20 Temple Avenue". The street
      keyword is extracted (e.g. "TEMPLE") and only parcels whose stored
      address contains that keyword are kept. Parcels with no address are
      kept only when no filter is active.

    lot_ids: optional list of lot identifiers (PAMS_PIN) to filter by.
      If provided, only parcels matching these IDs are kept (takes precedence
      over address_filter).
    """
    keyword = _street_keyword(address_filter) if address_filter else ""
    errors  = []

    for label, fn in [("Regrid", _fetch_via_regrid), ("NJGIN", _fetch_via_njgin)]:
        try:
            records = fn(lat, lng, radius_m)

            if lot_ids:
                # Filter by specific lot identifiers (takes precedence)
                kept = [
                    r for r in records
                    if r.get("pams_pin") in lot_ids
                ]
                if not kept and records:
                    kept = records[:1]
            elif keyword:
                kept = [
                    r for r in records
                    if keyword in r["address"]    # address matches street
                ]
                # Always include at least one result even if filter removes all
                if not kept:
                    kept = records[:1]
            else:
                kept = records

            for r in kept:
                lot_info = f" [{r.get('pams_pin')}]" if r.get("pams_pin") else ""
                print(f"    ✓ {r['address'] or '(no address)'}{lot_info}  "
                      f"vertices={len(r['coords'])}")

            print(f"  → {len(kept)}/{len(records)} parcel(s) kept via {label}")
            return [r["coords"] for r in kept]

        except Exception as e:
            print(f"  [!] {label} failed: {e}")
            errors.append(f"{label}: {e}")

    raise RuntimeError(
        f"Both sources failed for ({lat}, {lng}):\n" + "\n".join(errors)
    )


if __name__ == "__main__":
    boundaries = fetch_parcel_boundaries(
        40.90080, -74.04010,
        radius_m=80,
        address_filter="20 Temple Avenue",
    )
    print(f"\n{len(boundaries)} parcels:")
    for i, b in enumerate(boundaries):
        print(f"  {i+1}: {len(b)} vertices  first={b[0]}")
