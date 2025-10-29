import typesense
import os
from dotenv import load_dotenv
from shapely.geometry import Point, Polygon
import ast  # safer than eval
import folium

load_dotenv()

# ---------------------------
# Connect to Typesense
# ---------------------------
client = typesense.Client({
    "api_key": os.getenv("TYPESENSE_ADMIN_KEY_PERSONAL"),  # admin key
    "nodes": [{
        "host": os.getenv("TYPESENSE_HOST_PERSONAL"),
        "port": os.getenv("TYPESENSE_PORT_PERSONAL"),
        "protocol": os.getenv("TYPESENSE_PROTOCOL_PERSONAL")
    }],
    "connection_timeout_seconds": 5
})

collection = "stores_multi_polygon"
document_id = "multi_001"  # your multi-polygon document ID

# ---------------------------
# Fetch document
# ---------------------------
try:
    doc = client.collections[collection].documents[document_id].retrieve()
except Exception as e:
    print("❌ Error fetching document:", e)
    exit()

# Store names
store_names = ["Koramangala Store", "Indiranagar Store", "Whitefield Store"]

# Convert stored JSON strings back to lists of coordinates
multi_polygons = [ast.literal_eval(p) for p in doc["multi_polygon_coords"]]

# ---------------------------
# Function to check delivery
# ---------------------------
def check_delivery(customer_lat, customer_lon):
    customer_point = Point(customer_lat, customer_lon)
    for idx, coords in enumerate(multi_polygons):
        polygon = Polygon(coords)
        if polygon.contains(customer_point):
            return store_names[idx]
    return None

# ---------------------------
# Customer location
# ---------------------------
customer_location = (12.935, 77.633)
deliverable_store = check_delivery(*customer_location)

if deliverable_store:
    print(f"✅ Customer is deliverable by {deliverable_store}")
else:
    print("❌ Customer is not deliverable by any store")

# ---------------------------
# Visualize polygons and customer
# ---------------------------
m = folium.Map(location=customer_location, zoom_start=13, tiles="cartodb positron")
colors = ["blue", "green", "orange"]

for idx, coords in enumerate(multi_polygons):
    folium.Polygon(
        locations=coords,
        color=colors[idx],
        weight=3,
        fill=True,
        fill_opacity=0.4,
        popup=store_names[idx]
    ).add_to(m)

# Customer marker
folium.Marker(
    location=customer_location,
    popup=f"Customer Location\nDeliverable: {deliverable_store if deliverable_store else 'No'}",
    icon=folium.Icon(color="red")
).add_to(m)

# Save map
m.save("delivery_zones_map.html")
print("✅ Map saved as delivery_zones_map.html — open it in your browser!")
