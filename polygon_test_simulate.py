import typesense
import os
from dotenv import load_dotenv

load_dotenv()

# Connect to Typesense (Search/Admin key needed for create)
client = typesense.Client({
    "api_key": os.getenv("TYPESENSE_ADMIN_KEY_PERSONAL"),  # Use admin key for inserts
    "nodes": [{
        "host": os.getenv("TYPESENSE_HOST_PERSONAL"),
        "port": os.getenv("TYPESENSE_PORT_PERSONAL"),
        "protocol": os.getenv("TYPESENSE_PROTOCOL_PERSONAL")
    }],
    "connection_timeout_seconds": 5
})

# Create a test collection with a field for multi-polygons
schema = {
    "name": "stores_multi_polygon",
    "fields": [
        {"name": "store_name", "type": "string", "facet": True},
        {"name": "multi_polygon_coords", "type": "string[]", "facet": False},  # store polygons as array of JSON strings
        {"name": "lat_long", "type": "geopoint", "facet": False}
    ],
    "default_sorting_field": "",  # <- remove or leave blank
}


# Create collection (ignore if already exists)
try:
    client.collections.create(schema)
    print("✅ Collection created")
except Exception as e:
    print("⚠️ Collection may already exist:", e)

# Simulate 3 polygons (flattened for simplicity)
koramangala = [[12.9349, 77.6275], [12.9355, 77.6330], [12.9300, 77.6350], [12.9280, 77.6280]]
indiranagar = [[12.978, 77.640], [12.982, 77.645], [12.975, 77.648], [12.973, 77.642]]
whitefield = [[12.969, 77.740], [12.972, 77.750], [12.960, 77.752], [12.958, 77.742]]

# Insert as JSON strings in one array
document = {
    "id": "multi_001",
    "store_name": "My Multi-Polygon Store",
    "lat_long": [12.96, 77.62],
    "multi_polygon_coords": [
        str(koramangala),
        str(indiranagar),
        str(whitefield)
    ]
}

# Insert document
try:
    client.collections["stores_multi_polygon"].documents.create(document)
    print("✅ Multi-polygon document inserted")
except Exception as e:
    print("❌ Error inserting document:", e)
