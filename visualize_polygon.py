import typesense
import os
from dotenv import load_dotenv
import folium

load_dotenv()

# Connect to Typesense
client = typesense.Client({
    "api_key": os.getenv("TYPESENSE_SEARCH_KEY_COMPANY"),
    "nodes": [{
        "host": os.getenv("TYPESENSE_HOST_COMPANY"),
        "port": os.getenv("TYPESENSE_PORT_COMPANY"),
        "protocol": os.getenv("TYPESENSE_PROTOCOL_COMPANY")
    }],
    "connection_timeout_seconds": 5
})

collection = "stores"

# Fetch documents with polygon_coords
try:
    results = client.collections[collection].documents.search({
        "q": "*",
        "query_by": "name,address",
        "per_page": 50
    })
except Exception as e:
    print("❌ Error fetching documents:", e)
    exit()

# Initialize map centered around Bangalore
map_center = [12.96, 77.62]
m = folium.Map(location=map_center, zoom_start=11, tiles="cartodb positron")

# Helper to convert flat polygon list to [[lat, lon], ...]
def flat_to_pairs(flat_list):
    return [[flat_list[i], flat_list[i+1]] for i in range(0, len(flat_list), 2)]

# Add polygons and markers
for hit in results.get("hits", []):
    doc = hit["document"]
    name = doc.get("name", "Unnamed Store")
    coords_flat = doc.get("polygon_coords")
    lat_long = doc.get("lat_long")

    if coords_flat:
        polygon_coords = flat_to_pairs(coords_flat)
        folium.Polygon(
            locations=polygon_coords,
            color="blue",
            weight=3,
            fill=True,
            fill_opacity=0.3,
            popup=name
        ).add_to(m)

    # Add store center marker
    if lat_long:
        folium.Marker(
            location=lat_long,
            popup=f"{name} Center",
            icon=folium.Icon(color="red")
        ).add_to(m)

# Save map
m.save("typesense_store_zones_map.html")
print("✅ Map saved as typesense_store_zones_map.html — open it in your browser!")


# import folium

# # Example polygon_coords from your document (Koramangala zone)
# coords_flat = [
#     13.07329693921447, 77.59996347738645,
#     13.0575393306692, 77.54338199537034,
#     13.04553562758621, 77.52078677777263,
#     13.0277312877574, 77.5019452401899,
#     12.9886434007387, 77.50681716810655,
#     12.93898695960671, 77.4972119424622,
#     12.87533176303192, 77.4964911574174,
#     12.84444111307189, 77.54612620846278,
#     12.83484594230041, 77.57975782597458,
#     12.82056461115909, 77.62341409520354,
#     12.80481632146321, 77.6869380384229,
#     12.8182562482213, 77.74369764182472,
#     12.86104384239327, 77.77298736321268,
#     12.90201893596934, 77.78222494274206,
#     12.94537091039199, 77.78187006791245,
#     12.96569643468558, 77.78370386855718,
#     13.00110200684401, 77.76660383807697,
#     13.03090205676232, 77.7348343356848,
#     13.05994551793935, 77.68158259942265
# ]

# # Convert flat list to list of [lat, lon] pairs
# polygon_coords = [[coords_flat[i], coords_flat[i+1]] for i in range(0, len(coords_flat), 2)]

# # Center of the map (Koramangala)
# center = [12.9349, 77.6275]

# # Create the map
# m = folium.Map(location=center, zoom_start=12, tiles="cartodb positron")

# # Add polygon layer
# folium.Polygon(
#     locations=polygon_coords,
#     color="blue",
#     weight=3,
#     fill=True,
#     fill_opacity=0.4,
#     popup="KORAMANGALA_STORE Zone"
# ).add_to(m)

# # Add a marker for the store location
# folium.Marker(
#     location=center,
#     popup="Store Center: Koramangala",
#     icon=folium.Icon(color="red")
# ).add_to(m)

# # Save to HTML file
# m.save("koramangala_polygon_map.html")
# print("✅ Map saved as koramangala_polygon_map.html — open it in your browser!")
# # 