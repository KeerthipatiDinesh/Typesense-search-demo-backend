import typesense
import os
from dotenv import load_dotenv

load_dotenv()

# ---------------------------
# Connect to Typesense
# ---------------------------
client = typesense.Client({
    "api_key": os.getenv("TYPESENSE_SEARCH_KEY_PERSONAL"),  # search key is enough
    "nodes": [{
        "host": os.getenv("TYPESENSE_HOST_PERSONAL"),
        "port": os.getenv("TYPESENSE_PORT_PERSONAL"),
        "protocol": os.getenv("TYPESENSE_PROTOCOL_PERSONAL")
    }],
    "connection_timeout_seconds": 5
})

collection = "stores_multi_polygon"

# ---------------------------
# Example: filter query using multi-polygon field
# ---------------------------
# NOTE: This is intentionally using one of the polygons from your multi_polygon_coords
# Typesense expects a single polygon per geopolygon field
try:
    results = client.collections[collection].documents.search({
        "q": "*",
        "filter_by": "multi_polygon_coords:([12.93492854487048,77.62751565956724,12.945,77.63,12.935,77.635,12.934,77.628])"
    })
    print(results)
except Exception as e:
    print("❌ Typesense error:", e)
