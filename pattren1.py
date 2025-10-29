
import json

input_file = "personal_facility_products2_export.json"
output_file = "personal_facility_products2_export.jsonl"

# Read JSON file
with open(input_file, "r", encoding="utf-8") as infile:
    data = json.load(infile)

# Write JSONL file
with open(output_file, "w", encoding="utf-8") as outfile:
    for record in data:
        json.dump(record, outfile, ensure_ascii=False)  # <-- crucial part
        outfile.write("\n")

print(f"✅ Converted {len(data)} records to JSONL without losing Unicode characters!")



# import requests

# TYPESENSE_HOST = "https://c9khu0sbjg2zepixp-1.a1.typesense.net"
# API_KEY = "z1vrbcw8g6U2Qe9UfYxXxFmQQssVgeBA"
# COLLECTION_NAME = "personal_facility_products3"

# export_url = f"{TYPESENSE_HOST}/collections/{COLLECTION_NAME}/documents/export"
# headers = {"X-TYPESENSE-API-KEY": API_KEY}

# resp = requests.get(export_url, headers=headers)

# if resp.status_code == 200:
#     with open(f"{COLLECTION_NAME}_export.json", "w", encoding="utf-8") as f:
#         f.write(resp.text)
#     print(f"Saved {COLLECTION_NAME}_export.json")
# else:
#     print(f"Failed to export {COLLECTION_NAME}: {resp.status_code} {resp.text}")
