# pattern2_nonoverlap_5_polygons.py
import os
import sys
from dotenv import load_dotenv
import typesense
import folium

load_dotenv()

# -------------------------
# Helpers
# -------------------------
def flat_to_pairs(flat):
    if len(flat) % 2 != 0:
        raise ValueError("Flat coords must be even-length (lat,lon pairs).")
    return [(flat[i], flat[i+1]) for i in range(0, len(flat), 2)]

def pairs_to_flat(pairs):
    flat = []
    for lat, lon in pairs:
        flat.extend([lat, lon])
    return flat

def centroid_of_flat(flat):
    pairs = flat_to_pairs(flat)
    lat = sum(p[0] for p in pairs) / len(pairs)
    lon = sum(p[1] for p in pairs) / len(pairs)
    return lat, lon

def shrink_flat_coords(flat, factor=0.5):
    """
    Shrink polygon toward its centroid by `factor` (0..1).
    factor = 1 -> unchanged, factor = 0.5 -> half size toward centroid.
    """
    pairs = flat_to_pairs(flat)
    cx, cy = centroid_of_flat(flat)
    shrunk = []
    for (lat, lon) in pairs:
        new_lat = cx + (lat - cx) * factor
        new_lon = cy + (lon - cy) * factor
        shrunk.append(new_lat)
        shrunk.append(new_lon)
    return shrunk

def shift_flat_coords(flat, lat_shift=0.0, lon_shift=0.0):
    if len(flat) % 2 != 0:
        raise ValueError("Flat coords length must be even")
    shifted = []
    for i in range(0, len(flat), 2):
        shifted.append(flat[i] + lat_shift)
        shifted.append(flat[i+1] + lon_shift)
    return shifted

# -------------------------
# Load env and connect to Typesense
# -------------------------
TYPESENSE_API_KEY = os.getenv("TYPESENSE_ADMIN_KEY_PERSONAL")
TYPESENSE_HOST = os.getenv("TYPESENSE_HOST_PERSONAL")
TYPESENSE_PORT = os.getenv("TYPESENSE_PORT_PERSONAL")
TYPESENSE_PROTOCOL = os.getenv("TYPESENSE_PROTOCOL_PERSONAL")

if not all([TYPESENSE_API_KEY, TYPESENSE_HOST, TYPESENSE_PORT, TYPESENSE_PROTOCOL]):
    print("❌ Missing Typesense env vars. Set in .env")
    sys.exit(1)

client = typesense.Client({
    "api_key": TYPESENSE_API_KEY,
    "nodes": [{
        "host": TYPESENSE_HOST,
        "port": TYPESENSE_PORT,
        "protocol": TYPESENSE_PROTOCOL
    }],
    "connection_timeout_seconds": 5
})

stores_collection = "stores_simple"
store_polygons_collection = "store_polygons_simple"

stores_schema = {
    "name": stores_collection,
    "fields": [
        {"name": "store_id", "type": "string"},
        {"name": "name", "type": "string"},
        {"name": "lat", "type": "float"},
        {"name": "lon", "type": "float"},
        {"name": "is_active", "type": "bool"}
    ]
}

store_polygons_schema = {
    "name": store_polygons_collection,
    "fields": [
        {"name": "poly_id", "type": "string"},
        {"name": "store_id", "type": "string"},
        {"name": "name", "type": "string"},
        {"name": "polygon", "type": "geopolygon"}
    ]
}

def ensure_collection(schema):
    try:
        client.collections[schema["name"]].retrieve()
        print(f"ℹ️ Collection `{schema['name']}` exists.")
    except Exception:
        client.collections.create(schema)
        print(f"✅ Created collection `{schema['name']}`.")

ensure_collection(stores_schema)
ensure_collection(store_polygons_schema)

# -------------------------
# Insert one store (metadata)
# -------------------------
store = {
    "id": "store_1231704",
    "store_id": "store_1231704",
    "name": "Lucknow Mati Warehouse",
    "address": "Mati, Lucknow, Uttar Pradesh",
    "lat": 26.8496217,
    "lon": 81.0072193,
    "pincode": "226016",
    "is_active": True
}

stores_docs = client.collections[stores_collection].documents
try:
    stores_docs.create(store)
    print("✅ Inserted store document.")
except Exception:
    stores_docs.upsert(store)
    print("🔁 Upserted store document.")

# -------------------------
# Base polygon from your sample (kept as-is)
# -------------------------
base_flat = [
    26.83715967075094,80.98031783017997,
    26.8227593774279,80.99017484880719,
    26.81873929807582,81.02527959860683,
    26.83354644642609,81.01408079088037,
    26.84202297439462,81.00927998033289,
    26.84631595339761,81.00828612229492,
    26.84967115466691,81.00792814268009,
    26.85276717638397,81.00745623315962,
    26.85597198796561,81.00370390797586,
    26.85876868710855,80.99052599899616
]

# -------------------------
# Create 5 non-overlapping polygons:
# Strategy:
# 1) shrink the base polygon by factor (so it's smaller)
# 2) shift each shrunk polygon to a distinct nearby place
# Shifts chosen to be sufficiently far to avoid overlap (~0.006+ degrees ≈ 600-700m),
# but still "near" relative to city-level map.
# -------------------------
shrink_factor = 0.5   # reduce polygon size to half to help avoid overlap
shrunk_base = shrink_flat_coords(base_flat, factor=shrink_factor)

# Shifts (lat_shift, lon_shift). These are roughly ~0.004 - 0.008 degrees apart.
# 0.001 degree latitude ≈ 111 m; longitude varies by latitude (~100 km * cos(lat))
# Using 0.006..0.01 to separate polygons by several hundred meters.
shifts = [
    (0.0000, 0.0000),   # center
    (0.0060, 0.0040),   # NE ~ 600m lat, 400m lon
    (-0.0055, 0.0055),  # SE / SW etc (spread out)
    (0.0075, -0.0045),
    (-0.0070, -0.0060)
]

poly_docs_api = client.collections[store_polygons_collection].documents
inserted_poly_ids = []

for idx, (dlat, dlon) in enumerate(shifts, start=1):
    shifted = shift_flat_coords(shrunk_base, lat_shift=dlat, lon_shift=dlon)
    poly_doc = {
        "id": f"poly_1231704_nonovl_{idx}",
        "poly_id": f"poly_1231704_nonovl_{idx}",
        "store_id": store["store_id"],
        "name": f"{store['name']} - nonovl_poly_{idx}",
        "polygon": shifted
    }
    try:
        poly_docs_api.create(poly_doc)
        print(f"✅ Inserted polygon doc {poly_doc['id']}")
    except Exception:
        poly_docs_api.upsert(poly_doc)
        print(f"🔁 Upserted polygon doc {poly_doc['id']}")
    inserted_poly_ids.append(poly_doc["id"])

# -------------------------
# Query: find polygons that contain the test customer point
# -------------------------
# Choose a test customer located near the center polygon, or adjust to hit other ones.
customer = (26.843, 81.008)  # tweak to target different polygons

search_params = {
    "q": "*",
    "query_by": "name",
    "filter_by": f"polygon:({customer[0]},{customer[1]})",
    "per_page": 100
}

res = client.collections[store_polygons_collection].documents.search(search_params)
print("🔎 Polygon documents matching point:", res.get("found", 0))
matched_poly_docs = [hit["document"] for hit in res.get("hits", [])]
matched_store_ids = {d["store_id"] for d in matched_poly_docs}
print("🏬 Stores covering point (deduped):", matched_store_ids)
for d in matched_poly_docs:
    print(" - matched poly_id:", d["poly_id"], "name:", d["name"])

# -------------------------
# Visualize (Folium)
# -------------------------
m = folium.Map(location=customer, zoom_start=13)
colors = ["blue", "green", "red", "orange", "purple"]

for i, pid in enumerate(inserted_poly_ids, start=1):
    doc = client.collections[store_polygons_collection].documents[pid].retrieve()
    pairs = flat_to_pairs(doc["polygon"])
    folium.Polygon(locations=pairs,
                   color=colors[(i-1) % len(colors)],
                   fill=True, fill_opacity=0.18,
                   popup=doc["poly_id"]).add_to(m)

# store marker (center roughly)
folium.Marker(location=[store["lat"], store["lon"]],
              popup=store["name"],
              icon=folium.Icon(color="cadetblue", icon="home")).add_to(m)

# customer marker
folium.Marker(location=customer,
              popup="Customer",
              icon=folium.Icon(color="purple")).add_to(m)

m.save("pattern2.html")
print("🗺️ Map saved to pattern2.html")
