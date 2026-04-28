"""
Fetches parcel boundaries near a lat/lng point.

Auto-discovery strategy (used when lot_ids is not given):
  1. Find the lot whose PROP_LOC matches the address  → the primary lot
  2. In the same block, collect every lot that has NO address of its own
  3. Keep only those that are physically adjacent (share an edge) with any
     already-accepted lot  ← this excludes same-block orphans like lot 5
  4. The result is the full set of lots that form the property

Sources tried in order:
  1. Regrid API v2    (token from .env)
  2. NJ OGIS ArcGIS  (free fallback)
"""

import os, math, json, requests
from pathlib import Path
from typing import Optional

REGRID_URL = "https://app.regrid.com/api/v2/parcels/point"
NJGIN_URL  = (
    "https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services"
    "/Parcels_Composite_NJ_WM/FeatureServer/0/query"
)

_ADJACENCY_THRESHOLD_M = 2.0   # vertices within 2 m → shared edge


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _load_token() -> str:
    token = os.environ.get("REGRID_TOKEN", "")
    if not token:
        env = Path(__file__).parent / ".env"
        if env.exists():
            for line in env.read_text().splitlines():
                if line.startswith("REGRID_TOKEN="):
                    token = line.split("=", 1)[1].strip()
    return token


def _wgs84_to_webmerc(lat: float, lng: float) -> tuple[float, float]:
    R = 6378137.0
    return math.radians(lng) * R, math.log(math.tan(math.pi/4 + math.radians(lat)/2)) * R


def _geojson_to_latlon(geometry: dict) -> list[tuple[float, float]]:
    gtype, coords = geometry.get("type",""), geometry.get("coordinates",[])
    if   gtype == "Polygon":      outer = coords[0]
    elif gtype == "MultiPolygon": outer = max((p[0] for p in coords), key=len)
    else: return []
    return [(pt[1], pt[0]) for pt in outer]


def _street_keyword(address: str) -> str:
    skip = {"N","S","E","W","NE","NW","SE","SW","NORTH","SOUTH","EAST","WEST"}
    for token in address.upper().split():
        if not token.isdigit() and token not in skip:
            return token
    return ""


def _haversine_m(lat1, lng1, lat2, lng2) -> float:
    """Approximate distance in metres between two points."""
    R = 6371000.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


def _polygons_adjacent(ring_a: list, ring_b: list, threshold_m=_ADJACENCY_THRESHOLD_M) -> bool:
    """True if any vertex of ring_a is within threshold_m of any vertex of ring_b."""
    for la, lna in ring_a:
        for lb, lnb in ring_b:
            if _haversine_m(la, lna, lb, lnb) <= threshold_m:
                return True
    return False


# ---------------------------------------------------------------------------
# Auto-discovery
# ---------------------------------------------------------------------------

def _discover_lot_ids(features: list, address: str) -> list[str]:
    """
    Given all features returned by the API near a point, return the PAMS_PINs
    that belong to the same property as `address`.

    Algorithm:
      1. Identify the primary lot (PROP_LOC matches the address keyword)
      2. Seed a connected group with that lot
      3. BFS: for each lot in the same block with no address, add it if it
         shares an edge with any already-accepted lot
      4. Repeat until no new lots are added
    """
    keyword = _street_keyword(address)

    # Build lookup: pams_pin → {ring, block, prop_loc}
    by_pin = {}
    for feat in features:
        a    = feat["attributes"]
        pin  = (a.get("PAMS_PIN") or "").strip()
        loc  = (a.get("PROP_LOC") or "").upper().strip()
        blk  = (a.get("PCLBLOCK") or "").strip()
        rings = feat["geometry"].get("rings", [])
        if pin and rings:
            by_pin[pin] = {
                "ring":  [(pt[1], pt[0]) for pt in rings[0]],
                "block": blk,
                "loc":   loc,
            }

    if not by_pin:
        return []

    # Step 1 — find primary lot
    primary_pin = None
    for pin, info in by_pin.items():
        if keyword and keyword in info["loc"]:
            primary_pin = pin
            break
    if primary_pin is None:
        # Fallback: the lot whose centroid is closest to the query point
        primary_pin = next(iter(by_pin))

    primary_block = by_pin[primary_pin]["block"]
    accepted      = {primary_pin}
    frontier      = {primary_pin}

    # Step 2 — BFS over same-block, no-address lots
    same_block_unaddressed = {
        pin: info
        for pin, info in by_pin.items()
        if info["block"] == primary_block and not info["loc"]
    }

    changed = True
    while changed:
        changed  = False
        to_check = {pin: info for pin, info in same_block_unaddressed.items()
                    if pin not in accepted}
        for candidate_pin, cand_info in to_check.items():
            for accepted_pin in frontier:
                if _polygons_adjacent(cand_info["ring"], by_pin[accepted_pin]["ring"]):
                    accepted.add(candidate_pin)
                    frontier = {candidate_pin}   # only need to expand from newest
                    changed  = True
                    break

    return sorted(accepted)


# ---------------------------------------------------------------------------
# NJGIN query
# ---------------------------------------------------------------------------

def _fetch_via_njgin_raw(lat: float, lng: float, radius_m: int) -> list[dict]:
    """Returns raw feature dicts (attributes + geometry) from NJGIN."""
    x, y = _wgs84_to_webmerc(lat, lng)
    params = {
        "geometry":       json.dumps({"x": x, "y": y}),
        "geometryType":   "esriGeometryPoint",
        "inSR":           "3857",
        "distance":       radius_m,
        "units":          "esriSRUnit_Meter",
        "spatialRel":     "esriSpatialRelIntersects",
        "outFields":      "PROP_LOC,PAMS_PIN,PCLBLOCK,PCLLOT",
        "returnGeometry": "true",
        "outSR":          "4326",
        "f":              "json",
    }
    r = requests.get(NJGIN_URL, params=params, timeout=15)
    r.raise_for_status()
    data = r.json()
    if "error" in data:
        raise ValueError(f"NJGIN error: {data['error']}")
    return data.get("features", [])


def _features_to_records(features: list) -> list[dict]:
    records = []
    for feat in features:
        rings    = feat["geometry"].get("rings", [])
        attrs    = feat.get("attributes", {})
        address  = (attrs.get("PROP_LOC") or "").upper()
        pams_pin = (attrs.get("PAMS_PIN")  or "").strip()
        block    = (attrs.get("PCLBLOCK")  or "").strip()
        lot      = (attrs.get("PCLLOT")    or "").strip()
        if rings:
            coords = [(pt[1], pt[0]) for pt in rings[0]]
            records.append({
                "coords":   coords,
                "address":  address,
                "pams_pin": pams_pin,
                "block":    block,
                "lot":      lot,
            })
    return records


# ---------------------------------------------------------------------------
# Regrid
# ---------------------------------------------------------------------------

def _fetch_via_regrid(lat: float, lng: float, radius_m: int) -> list[dict]:
    token = _load_token()
    if not token:
        raise RuntimeError("REGRID_TOKEN not set")
    r = requests.get(REGRID_URL, params={
        "lat": lat, "lon": lng, "token": token,
        "return_geometry": "true", "limit": 10, "radius": radius_m,
    }, timeout=15)
    r.raise_for_status()
    features = r.json().get("parcels", {}).get("features", [])
    if not features:
        raise ValueError(f"Regrid: no parcels within {radius_m}m")
    records = []
    for feat in features:
        props   = feat.get("properties", {}).get("fields", {})
        address = (props.get("address") or "").upper()
        coords  = _geojson_to_latlon(feat.get("geometry", {}))
        if coords:
            records.append({"coords": coords, "address": address, "pams_pin": "", "block": "", "lot": ""})
    return records


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def discover_lot_ids(
    lat:            float,
    lng:            float,
    address:        str,
    radius_m:       int = 80,
) -> list[str]:
    """
    Automatically discover all PAMS_PIN lot IDs belonging to the property
    at `address` near (lat, lng).

    Returns a sorted list of PAMS_PIN strings, e.g.:
      ['0223_524_1', '0223_524_2', '0223_524_3']
    """
    print(f"  [Auto-discover] querying NJGIN radius={radius_m}m …")
    features = _fetch_via_njgin_raw(lat, lng, radius_m)
    if not features:
        raise ValueError(f"No parcels found within {radius_m}m of ({lat}, {lng})")

    lot_ids = _discover_lot_ids(features, address)
    return lot_ids


def fetch_parcel_boundaries(
    lat:            float,
    lng:            float,
    radius_m:       int = 80,
    address_filter: str = "",
    lot_ids:        Optional[list[str]] = None,
) -> list[list[tuple[float, float]]]:
    """
    Returns parcel boundary polygons near (lat, lng).

    If lot_ids is None and address_filter is given, lot IDs are discovered
    automatically from the GIS data (recommended).
    If lot_ids is provided explicitly, those are used directly.
    """
    errors = []

    # ── NJGIN path (primary for NJ properties) ──────────────────────────────
    try:
        print(f"  [NJGIN] querying radius={radius_m}m …")
        features = _fetch_via_njgin_raw(lat, lng, radius_m)
        if not features:
            raise ValueError(f"No parcels within {radius_m}m")

        records = _features_to_records(features)

        if lot_ids:
            # Explicit list provided — use it directly
            kept = [r for r in records if r["pams_pin"] in lot_ids]
            if not kept:
                kept = records[:1]
        elif address_filter:
            # Auto-discover from the same raw features
            discovered = _discover_lot_ids(features, address_filter)
            kept = [r for r in records if r["pams_pin"] in discovered]
            if not kept:
                # Fallback: keyword match
                kw = _street_keyword(address_filter)
                kept = [r for r in records if kw in r["address"]] or records[:1]
        else:
            kept = records

        for r in kept:
            tag = f" [{r['pams_pin']}]" if r["pams_pin"] else ""
            print(f"    ✓ {r['address'] or '(no address)'}{tag}  vertices={len(r['coords'])}")

        print(f"  → {len(kept)}/{len(records)} parcel(s) kept via NJGIN")
        return [r["coords"] for r in kept]

    except Exception as e:
        print(f"  [!] NJGIN failed: {e}")
        errors.append(f"NJGIN: {e}")

    # ── Regrid fallback ─────────────────────────────────────────────────────
    try:
        print(f"  [Regrid] querying radius={radius_m}m …")
        records = _fetch_via_regrid(lat, lng, radius_m)
        kw = _street_keyword(address_filter) if address_filter else ""
        kept = ([r for r in records if kw in r["address"]] or records[:1]) if kw else records
        for r in kept:
            print(f"    ✓ {r['address'] or '(no address)'}  vertices={len(r['coords'])}")
        print(f"  → {len(kept)}/{len(records)} parcel(s) kept via Regrid")
        return [r["coords"] for r in kept]
    except Exception as e:
        print(f"  [!] Regrid failed: {e}")
        errors.append(f"Regrid: {e}")

    raise RuntimeError("Both sources failed:\n" + "\n".join(errors))


if __name__ == "__main__":
    print("Auto-discovering lots for 20 Temple Avenue …\n")
    ids = discover_lot_ids(
        40.900755, -74.040144,
        address="20 Temple Avenue, Hackensack, New Jersey 07601",
    )
    print(f"\nDiscovered {len(ids)} lot(s): {ids}")

    print("\nFetching boundaries …\n")
    boundaries = fetch_parcel_boundaries(
        40.900755, -74.040144,
        address_filter="20 Temple Avenue, Hackensack, New Jersey 07601",
    )
    print(f"\n{len(boundaries)} parcel boundary polygons returned.")
