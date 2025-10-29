import typesense
import os
from dotenv import load_dotenv
import folium

load_dotenv()

# ---------------------------
# Connect to Typesense
# ---------------------------
client = typesense.Client({
    "api_key": os.getenv("TYPESENSE_ADMIN_KEY_PERSONAL"),  # Admin key
    "nodes": [{
        "host": os.getenv("TYPESENSE_HOST_PERSONAL"),
        "port": os.getenv("TYPESENSE_PORT_PERSONAL"),
        "protocol": os.getenv("TYPESENSE_PROTOCOL_PERSONAL")
    }],
    "connection_timeout_seconds": 5
})

collection_name = "stores_multi_polygon_test"

# ---------------------------
# Create collection with 3 geopolygons
# ---------------------------
schema = {
    "name": collection_name,
    "fields": [
        {"name": "store_name", "type": "string"},
        {"name": "polygon_1", "type": "geopolygon"},
        {"name": "polygon_2", "type": "geopolygon"},
        {"name": "polygon_3", "type": "geopolygon"},
    ]
}

try:
    client.collections.create(schema)
    print("🟢 Collection created!")
except Exception as e:
    print("⚠️ Collection may already exist:", e)

# ---------------------------
# Insert a document with 3 polygons
# ---------------------------
doc = {
    "id": "store_001",
    "store_name": "Store A",
    "polygon_1": [12.935, 77.610, 12.940, 77.620, 12.930, 77.625, 12.925, 77.615],
    "polygon_2": [12.950, 77.630, 12.955, 77.640, 12.945, 77.645, 12.940, 77.635],
    "polygon_3": [12.960, 77.620, 12.965, 77.630, 12.955, 77.635, 12.950, 77.625],
}

try:
    client.collections[collection_name].documents.create(doc)
    print("🟢 Document with 3 polygons inserted!")
except Exception as e:
    print("❌ Error inserting document:", e)

# ---------------------------
# Customer location
# ---------------------------
customer_location = (12.938, 77.618)  # lat, lon
found_polygons = []

# ---------------------------
# Check which polygon contains the customer
# ---------------------------
for i in range(1, 4):
    filter_query = f"polygon_{i}:({customer_location[0]},{customer_location[1]})"
    search_params = {
        "q": "*",
        "query_by": "store_name",
        "filter_by": filter_query
    }
    results = client.collections[collection_name].documents.search(search_params)
    if results['found'] > 0:
        found_polygons.append(f"polygon_{i}")

# Print result
if found_polygons:
    print(f"✅ Product is deliverable in: {found_polygons}")
else:
    print("❌ Product is not deliverable in any polygon")

# ---------------------------
# Visualization with Folium
# ---------------------------
m = folium.Map(location=customer_location, zoom_start=14)

# Add polygons with colors
colors = ["blue", "green", "red"]
for i in range(1, 4):
    polygon_coords = [doc[f"polygon_{i}"][j:j+2] for j in range(0, len(doc[f"polygon_{i}"]), 2)]
    folium.Polygon(
        locations=polygon_coords,
        color=colors[i-1],
        fill=True,
        fill_opacity=0.2,
        popup=f"Polygon {i}" + (" ✅" if f"polygon_{i}" in found_polygons else "")
    ).add_to(m)

# Add customer marker
folium.Marker(
    location=customer_location,
    popup="Customer",
    icon=folium.Icon(color="purple")
).add_to(m)

# Save map
m.save("multi_polygon_map.html")
print("🌐 Map saved as multi_polygon_map.html")
