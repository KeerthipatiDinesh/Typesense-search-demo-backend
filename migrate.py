import typesense
import os
import json
# -----------------------------
# Typesense personal instance
# -----------------------------
TYPESENSE_HOST = "c9khu0sbjg2zepixp-1.a1.typesense.net"
TYPESENSE_PORT = 443
TYPESENSE_PROTOCOL = "https"
TYPESENSE_ADMIN_KEY = "QUceK9iHnEoJ6WIxyO6Eehzc9lq2z0dq"

# -----------------------------
# Connect to Typesense
# -----------------------------
client = typesense.Client({
    "nodes": [{
        "host": TYPESENSE_HOST,
        "port": TYPESENSE_PORT,
        "protocol": TYPESENSE_PROTOCOL
    }],
    "api_key": TYPESENSE_ADMIN_KEY,
    "connection_timeout_seconds": 5
})





# Your collections
collection_a = "personal_facility_products2"   # source
collection_b = "personal_facility_products3"   # target

# ---------------------------
# Export data from collection A
# ---------------------------
source_docs_raw = client.collections[collection_a].documents.export().splitlines()

for line in source_docs_raw:
    try:
        doc_a = json.loads(line)
        
    except json.JSONDecodeError:
        continue

    name = doc_a.get("name")
    photos = doc_a.get("photos")
    thumbnail_image = doc_a.get("thumbnail_image")

    if not name:
        continue

    # ---------------------------
    # Search for same name in Collection B
    # ---------------------------
    result = client.collections[collection_b].documents.search({
        "q": name,
        "query_by": "name",
        "limit": 1
    })

    if result["hits"]:
        target_doc = result["hits"][0]["document"]
        target_id = target_doc["id"]

        # Update the fields in Collection B
        update_data = {}
        if photos:
            update_data["photos"] = photos
        if thumbnail_image:
            update_data["thumbnail_image"] = thumbnail_image

        if update_data:
            client.collections[collection_b].documents[target_id].update(update_data)
            print(f"✅ Updated '{name}' with photos and thumbnail_image")
    else:
        print(f"⚠️ No match found for '{name}' in {collection_b}")


# -----------------------------
# Source & Target Collections
# -----------------------------
# source_collection = "personal_facility_products1"
# target_collection = "personal_facility_products3"

# # Fields to keep in the new collection
# fields_to_keep = [
#     "created_at", "updated_at", "product_id", "variant_id", "name", "name_hi",
#     "description", "description_hi", "display_alias", "brand_id", "brand_name",
#     "category_id", "category_name", "collection_id", "collection_name",
#     "store_id", "store_name", "variant_name", "available_qty", "is_active",
#     "is_app", "is_available", "is_pos", "is_returnable", "max_purchase_limit",
#     "mrp", "selling_price", "selling_price_net", "cgst", "sgst", "igst",
#     "cess", "tax", "thumbnail_image", "photos", "parent_id", "parent_name",
#     "return_type", "return_window", "pack_size", "pack_uom_qty", "position",
#     "facility_code", "sku", "wh_sku", "tags"  # merged tags
# ]

# # -----------------------------
# # Fetch & migrate in batches
# # -----------------------------
# page = 1
# per_page = 250  # Typesense max limit per page

# while True:
#     search_results = client.collections[source_collection].documents.search({
#         "q": "*",
#         "query_by": "name,description,tags,tags_hi",
#         "page": page,
#         "per_page": per_page
#     })

#     hits = search_results.get("hits", [])
#     if not hits:
#         break

#     batch_docs = []

#     for hit in hits:
#         source_doc = hit["document"]
#         new_doc = {}

#         # Copy only required fields
#         for field in fields_to_keep:
#             if field in source_doc:
#                 new_doc[field] = source_doc[field]

#         # Merge tags + tags_hi
#         tags_en = source_doc.get("tags", [])
#         tags_hi = source_doc.get("tags_hi", [])
#         new_doc["tags"] = list(set(tags_en + tags_hi))

#         batch_docs.append(new_doc)

#     # Import batch into target collection
#     import_result = client.collections[target_collection].documents.import_(batch_docs)
#     print(f"Page {page} imported: {import_result}")

#     page += 1

# print("Migration completed!")
