"""
Enhanced Typesense Search API with Advanced Features
Tailored for personal_facility_products1 schema
"""

import os
import json
import re
import hashlib
from typing import Optional, List
from datetime import datetime

from fastapi import APIRouter
  # <-- required
from fastapi import FastAPI
from dotenv import load_dotenv
from fastapi import FastAPI, Query, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware


import logging
import typesense
import requests

router = APIRouter()

app = FastAPI()

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("enhanced_search")

app = FastAPI(title="Enhanced Product Search API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configuration
COLLECTION_NAME = "personal_facility_products1"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
NL_MODEL_ID = os.getenv("TYPESENSE_NL_MODEL_ID", "gemini-model")
DEFAULT_QUERY_BY = os.getenv("TYPESENSE_QUERY_BY", "name,description,category_name,tags")
TYPESENSE_API_KEY_HTTP = os.getenv("TYPESENSE_SEARCH_KEY_PERSONAL")
TYPESENSE_HOST = os.getenv("TYPESENSE_HOST_PERSONAL")
TYPESENSE_PORT = os.getenv("TYPESENSE_PORT_PERSONAL", "")
TYPESENSE_PROTOCOL = os.getenv("TYPESENSE_PROTOCOL_PERSONAL", "https")
TYPESENSE_API_ADMIN_KEY_HTTP = os.getenv("TYPESENSE_ADMIN_KEY_PERSONAL")


typesense_client = typesense.Client({
    "nodes": [{
        "host": os.getenv("TYPESENSE_HOST_PERSONAL"),
        "port": int(os.getenv("TYPESENSE_PORT_PERSONAL", 443)),
        "protocol": os.getenv("TYPESENSE_PROTOCOL_PERSONAL", "https"),
    }],
    "api_key": os.getenv("TYPESENSE_SEARCH_KEY_PERSONAL"),
    "connection_timeout_seconds": 5,
    "num_retries": 2,
})

def typesense_base() -> str:
    """Return base URL for Typesense"""
    if not TYPESENSE_PORT or TYPESENSE_PORT in ("", "0"):
        return f"{TYPESENSE_PROTOCOL}://{TYPESENSE_HOST}"
    return f"{TYPESENSE_PROTOCOL}://{TYPESENSE_HOST}:{TYPESENSE_PORT}"

# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def detect_script(text: Optional[str]) -> str:
    """Detect language from text script"""
    if not text:
        return "en"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    if re.search(r"[A-Za-z]", text):
        return "en"
    return "en"

def sanitize_query_by(qby: str) -> str:
    return ",".join([tok.strip() for tok in qby.split(",") if tok and tok.strip()])

def normalize_locale(loc: Optional[str]) -> str:
    """Normalize locale to supported values"""
    if not loc:
        return "en"
    l = str(loc).strip().lower()
    return l if l in ("en", "hi") else "en"



def format_product(doc: dict, locale: str = "en") -> dict:
    """Format product document for API response"""
    is_hindi = locale == "hi"
    
    return {
        "id": doc.get("id"),
        "product_id": doc.get("product_id"),
        "variant_id": doc.get("variant_id"),
        "name": doc.get("name_hi" if is_hindi else "name") or doc.get("name"),
        "description": doc.get("description_hi" if is_hindi else "description") or doc.get("description"),
        "display_alias": doc.get("display_alias_hi" if is_hindi else "display_alias") or doc.get("display_alias"),
        "brand": doc.get("brand_name_hi" if is_hindi else "brand_name") or doc.get("brand_name"),
        "category": doc.get("category_name_hi" if is_hindi else "category_name") or doc.get("category_name"),
        "collection": doc.get("collection_name_hi" if is_hindi else "collection_name") or doc.get("collection_name"),
        "variant": doc.get("variant_name_hi" if is_hindi else "variant_name") or doc.get("variant_name"),
        "price": {
            "mrp": doc.get("mrp"),
            "selling": doc.get("selling_price"),
            "discount_percent": round((1 - doc.get("selling_price", 0) / doc.get("mrp", 1)) * 100, 1) if doc.get("mrp", 0) > 0 else 0,
        },
        "stock": {
            "available": doc.get("available_qty", 0),
            "in_stock": doc.get("is_available", False),
        },
        "images": {
            "thumbnail": doc.get("thumbnail_image"),
            "photos": doc.get("photos", []),
        },
        "sku": doc.get("sku"),
        "tags": doc.get("tags_hi" if is_hindi else "tags") or doc.get("tags", []),
        "is_active": doc.get("is_active", False),
    }



@app.get("/api/v1/combined_search")
def combined_search(
    q: str = Query(..., min_length=1, description="Search query"),
    locale: str = Query("en", description="Language locale (en/hi)"),
    prefix: Optional[bool] = Query(True, description="Prefix match toggle for autocomplete"),
    infix: Optional[str] = Query("off", description="Infix mode: fallback / off"),
    limit: int = Query(10, ge=1, le=50, description="Max product suggestions/results"),
    suggest_limit: int = Query(5, ge=1, le=20, description="Max autocomplete suggestions"),
    nl_debug: bool = Query(False),
    nl_prompt_cache_ttl: Optional[int] = Query(None),
    query_by: Optional[str] = Query(None, description="Override query_by"),
    allow_typos: Optional[int] = Query(1, ge=0, le=2, description="Typo tolerance for NLS")
):
    """
    Combined search endpoint:
      - returns autocomplete suggestions (strict, prefix-first)
      - returns NLS (LLM) parsed query + results with typo tolerance
      - merges/deduplicates and returns a single response
    """
    q_str = q.strip()
    if not q_str:
        raise HTTPException(status_code=400, detail="Query required")

    locale_used = normalize_locale(locale)

    # decide query_by param (use sanitized value or default)
    raw_qby = query_by if query_by is not None else DEFAULT_QUERY_BY
    query_by_param = sanitize_query_by(raw_qby) or "name,description,category_name,tags"

    # --- 1) Lightweight autocomplete (strict) ---
    suggestions = []
    try:
        # fields and weights tuned by locale
        query_by_fields = "name,name_hi,display_alias,display_alias_hi,tags,tags_hi"
        weights = "6,7,5,5,3,3" if locale_used == "hi" else "7,6,5,5,3,3"

        ac_results = typesense_client.collections[COLLECTION_NAME].documents.search({
            "q": q_str,
            "query_by": query_by_fields,
            "query_by_weights": weights,
            "per_page": suggest_limit,
            "include_fields": "id,product_id,name,name_hi,display_alias,display_alias_hi,thumbnail_image,category_name,category_name_hi",
            "num_typos": 0,           # strict for autocomplete
            "prefix": prefix,
            "infix": infix,
            "limit_hits": suggest_limit,
            "exhaustive": False,
        })

        for hit in ac_results.get("hits", []):
            doc = hit.get("document", {})
            display_name = (
                doc.get("name_hi" if locale_used == "hi" else "name")
                or doc.get("name")
                or doc.get("name_hi")
            )
            category = doc.get("category_name_hi" if locale_used == "hi" else "category_name")
            suggestions.append({
                "id": doc.get("id"),
                "product_id": doc.get("product_id"),
                "text": display_name,
                "category": category,
                "image": doc.get("thumbnail_image"),
            })

    except Exception as e:
        # don't fail the entire endpoint on suggestion error — log and continue
        logger.exception("Autocomplete sub-query failed: %s", e)

    # --- 2) Ensure NL model exists (best-effort, same as before) ---
    nl_model_url = f"{typesense_base()}/nl_search_models"
    nl_payload = {
        "id": NL_MODEL_ID,
        "model_name": "google/gemini-2.5-flash",
        "api_key": GEMINI_API_KEY,
        "max_bytes": 16000,
        "temperature": 0.0
    }
    headers = {"X-TYPESENSE-API-KEY": TYPESENSE_API_KEY_HTTP, "Content-Type": "application/json"}
    try:
        cr = requests.post(nl_model_url, json=nl_payload, headers=headers, timeout=10)
        if cr.status_code not in (200, 201, 409):
            logger.warning(f"NL model creation returned {cr.status_code}: {cr.text}")
    except Exception as ex:
        logger.warning("Could not create NL model (will attempt search anyway): %s", ex)

    # --- 3) Typesense NLS call (LLM-powered search) ---
    search_url = f"{typesense_base()}/collections/{COLLECTION_NAME}/documents/search"
    params = {
        "q": q_str,
        "nl_query": "true",
        "nl_model_id": NL_MODEL_ID,
        "query_by": query_by_param,
        "num_typos": str(allow_typos),
        "per_page": str(limit),
    }
    if nl_debug:
        params["nl_query_debug"] = "true"
    if nl_prompt_cache_ttl is not None:
        params["nl_query_prompt_cache_ttl"] = str(nl_prompt_cache_ttl)

    try:
        r = requests.get(search_url, headers={"X-TYPESENSE-API-KEY": TYPESENSE_API_KEY_HTTP}, params=params, timeout=60)
        if r.status_code != 200:
            logger.error(f"Typesense NLS API error: {r.status_code} {r.text}")
            raise HTTPException(status_code=r.status_code, detail=r.text)

        ts_resp = r.json()
        parsed = ts_resp.get("parsed_nl_query")
        hits = ts_resp.get("hits", [])

        # format product results using your helper (limit to 'limit')
        products = [format_product(h.get("document", {}), locale=locale_used) for h in hits[:limit]]

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error during natural language search:")
        raise HTTPException(status_code=500, detail=str(e))

    # --- 4) Merge / dedupe suggestions + NLS results ---
    # Build a unique-products list preserving NLS ordering, but include suggestion-only items too.
    seen_product_ids = set()
    merged_products = []

    # first, add NLS products (main results)
    for p in products:
        pid = p.get("product_id") or p.get("id")
        if pid and pid not in seen_product_ids:
            merged_products.append(p)
            seen_product_ids.add(pid)

    # then, append any suggestion documents that are missing from main results (as lightweight records)
    for s in suggestions:
        pid = s.get("product_id") or s.get("id")
        if pid and pid not in seen_product_ids:
            # create a compact product-like object from suggestion
            merged_products.append({
                "id": s.get("id"),
                "product_id": s.get("product_id"),
                "title": s.get("text"),
                "category": s.get("category"),
                "thumbnail": s.get("image"),
                "source": "suggestion"
            })
            seen_product_ids.add(pid)

    response = {
        "success": True,
        "original_query": q_str,
        "locale": locale_used,
        "suggestions": suggestions,
        "parsed_nl_query": parsed,
        "results": merged_products,
        "raw_typesense_response": ts_resp
    }

    return response


# ============================================================================
# 1. AUTOCOMPLETE ENDPOINT
# ============================================================================

@app.get("/api/v1/autocomplete")
def autocomplete(
    q: str = Query(..., min_length=1, description="Search query"),
    locale: str = Query("en", description="Language locale (en/hi)"),
    prefix: Optional[bool] = Query(True, description="Prefix match toggle for autocomplete"),
    infix: Optional[str] = Query("off", description="Infix mode: fallback / off"),
    limit: int = Query(5, ge=1, le=10, description="Max suggestions")
):
    """
    🔍 Fast autocomplete suggestions
    Returns product names and aliases for dropdown
    
    Usage: GET /api/v1/autocomplete?q=pome&locale=en
    """
    q_str = q.strip()
    if len(q_str) < 2:
        return {"suggestions": []}
    
    locale_used = normalize_locale(locale)
    
    
    # Autocomplete should prioritize name fields with prefix matching
    query_by = "name,name_hi,display_alias,display_alias_hi,tags,tags_hi"
    weights = "6,7,5,5,3,3" if locale_used == "hi" else "7,6,5,5,3,3"
    
    try:
        results = typesense_client.collections[COLLECTION_NAME].documents.search({
            "q": q_str,
            "query_by": query_by,
            "query_by_weights": weights,
            "per_page": limit,
            "include_fields": "id,product_id,name,name_hi,display_alias,display_alias_hi,thumbnail_image,category_name,category_name_hi",
            "num_typos": 0,  # Exact matching for autocomplete
            "prefix": prefix,
            "infix": infix,
            "limit_hits": limit,
            "exhaustive": False,    
        })
        
        suggestions = []
        for hit in results.get("hits", []):
            doc = hit.get("document", {})
            display_name = (
                doc.get("name_hi" if locale_used == "hi" else "name") 
                or doc.get("name") 
                or doc.get("name_hi")
            )
            category = doc.get("category_name_hi" if locale_used == "hi" else "category_name")
            
            suggestions.append({
                "id": doc.get("id"),
                "product_id": doc.get("product_id"),
                "text": display_name,
                "category": category,
                "image": doc.get("thumbnail_image"),
            })
        
        response = {
            "suggestions": suggestions,
            "query": q_str,
            "locale": locale_used
        }
        
        return response
    
    except Exception as e:
        logger.exception(f"Autocomplete error: {e}")
        return {"suggestions": [], "error": str(e)}


# ============================================================================
# 2. MULTI-SEARCH ENDPOINT (Federated Search)
# ============================================================================

@app.get("/api/v1/multi-search")
def multi_search(
    q: str = Query(..., description="Search query"),
    locale: Optional[str] = Query(None, description="Language locale (auto if not given)"),
    per_page: int = Query(15, ge=1, le=50)
):
    """
    🚀 Multi-language aware federated search
    - Detects Hindi vs English automatically
    - Returns both English & Hindi fields in response
    - Used for unified frontend toggle (locale switch)
    """
    q_str = q.strip()
    if not q_str:
        raise HTTPException(status_code=400, detail="Query required")

    # Detect language automatically if locale not provided
    detected = detect_script(q_str)
    locale_used = normalize_locale(locale or detected)

    # Weighted field mapping (Hindi heavier if locale=hi)
    query_by_fields = [
        "name", "name_hi",
        "display_alias", "display_alias_hi",
        "description", "description_hi",
        "tags", "tags_hi",
        "brand_name", "brand_name_hi"
    ]
    if locale_used == "hi":
        weights = [3, 6, 3, 5, 2, 5, 3, 4, 3, 4]
    else:
        weights = [6, 3, 5, 3, 5, 2, 4, 3, 4, 3]

    include_fields = ",".join([
        "id", "product_id", "variant_id",
        "name", "name_hi",
        "description", "description_hi",
        "display_alias", "display_alias_hi",
        "brand_name", "brand_name_hi",
        "category_name", "category_name_hi",
        "collection_name", "collection_name_hi",
        "variant_name", "variant_name_hi",
        "selling_price", "mrp",
        "available_qty", "is_available", "is_active",
        "thumbnail_image", "photos",
        "tags", "tags_hi", "sku"
    ])

    multi_search_params = {
        "searches": [
            # Search 1: Autocomplete (prefix, fast)
            {
                "collection": COLLECTION_NAME,
                "q": q_str,
                "query_by": "name,name_hi,display_alias,display_alias_hi",
                "query_by_weights": "5,5,4,4",
                "prefix": True,
                "per_page": 5,
                "num_typos": 0,
                "include_fields": "id,product_id,name,name_hi,thumbnail_image,category_name,category_name_hi",
            },
            # Search 2: Full results (bilingual)
            {
                "collection": COLLECTION_NAME,
                "q": q_str,
                "query_by": ",".join(query_by_fields),
                "query_by_weights": ",".join(map(str, weights)),
                "per_page": per_page,
                "include_fields": include_fields,
                "prioritize_token_position": True,
                "prioritize_exact_match": True,
                "num_typos": 1,
            },
            # Search 3: Facets (no docs)
            {
                "collection": COLLECTION_NAME,
                "q": q_str,
                "query_by": ",".join(query_by_fields),
                "facet_by": "category_name,brand_name,collection_name",
                "max_facet_values": 15,
                "per_page": 0,
            }
        ]
    }

    try:
        response = typesense_client.multi_search.perform(multi_search_params, {})
        results = response.get("results", [])

        # --- Autocomplete ---
        autocomplete_hits = results[0].get("hits", [])
        autocomplete_list = [
            {
                "id": h["document"]["id"],
                "product_id": h["document"]["product_id"],
                "text": (
                    h["document"].get("name_hi") if locale_used == "hi"
                    else h["document"].get("name")
                ),
                "text_en": h["document"].get("name"),
                "text_hi": h["document"].get("name_hi"),
                "image": h["document"].get("thumbnail_image"),
                "category": (
                    h["document"].get("category_name_hi") if locale_used == "hi"
                    else h["document"].get("category_name")
                ),
            }
            for h in autocomplete_hits
        ]

        # --- Products ---
        product_hits = results[1].get("hits", [])
        products_list = []
        for h in product_hits:
            doc = h["document"]
            # return both languages
            products_list.append({
                "id": doc.get("id"),
                "product_id": doc.get("product_id"),
                "variant_id": doc.get("variant_id"),
                "name": doc.get("name_hi") if locale_used == "hi" else doc.get("name"),
                "name_en": doc.get("name"),
                "name_hi": doc.get("name_hi"),
                "description": doc.get("description_hi") if locale_used == "hi" else doc.get("description"),
                "description_en": doc.get("description"),
                "description_hi": doc.get("description_hi"),
                "display_alias": doc.get("display_alias_hi") if locale_used == "hi" else doc.get("display_alias"),
                "brand_name": doc.get("brand_name_hi") if locale_used == "hi" else doc.get("brand_name"),
                "brand_name_en": doc.get("brand_name"),
                "brand_name_hi": doc.get("brand_name_hi"),
                "category_name": doc.get("category_name_hi") if locale_used == "hi" else doc.get("category_name"),
                "category_name_en": doc.get("category_name"),
                "category_name_hi": doc.get("category_name_hi"),
                "collection_name": doc.get("collection_name_hi") if locale_used == "hi" else doc.get("collection_name"),
                "price": {
                    "mrp": doc.get("mrp"),
                    "selling": doc.get("selling_price"),
                },
                "images": {
                    "thumbnail": doc.get("thumbnail_image"),
                    "photos": doc.get("photos", []),
                },
                "tags": doc.get("tags_hi") if locale_used == "hi" else doc.get("tags"),
                "tags_en": doc.get("tags"),
                "tags_hi": doc.get("tags_hi"),
                "in_stock": doc.get("is_available", False),
            })

        # --- Facets ---
        facets_data = {}
        for facet in results[2].get("facets", []):
            field_name = facet["field_name"]
            facets_data[field_name] = [
                {"value": c["value"], "count": c["count"]}
                for c in facet.get("counts", [])[:10]
            ]

        payload = {
            "autocomplete": autocomplete_list,
            "products": products_list,
            "facets": facets_data,
            "meta": {
                "total": results[1].get("found", 0),
                "query": q_str,
                "locale": locale_used,
                "detected_locale": detected,
                "search_time_ms": sum(r.get("search_time_ms", 0) for r in results)
            }
        }

        return payload

    except Exception as e:
        logger.exception(f"Multi-search error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ========================================================================
# 2. NATURAL LANGUAGE SEARCH (Gemini + Typesense NL)
# ========================================================================

@app.get("/api/v1/natural-search")
def natural_language_search(
    q: str = Query(...),
    query_by: Optional[str] = Query(None),
    nl_debug: bool = Query(False),
    nl_prompt_cache_ttl: Optional[int] = Query(None)
):
    q_str = q.strip()
    if not q_str:
        raise HTTPException(status_code=400, detail="Query required")

    raw_qby = query_by if query_by is not None else DEFAULT_QUERY_BY
    query_by_param = sanitize_query_by(raw_qby)
    if not query_by_param:
        query_by_param = "name,description,category_name,tags"

    # 1) Ensure NL model exists
    nl_model_url = f"{typesense_base()}/nl_search_models"
    nl_payload = {
        "id": NL_MODEL_ID,
        "model_name": "google/gemini-2.5-flash",
        "api_key": GEMINI_API_KEY,
        "max_bytes": 16000,
        "temperature": 0.0
    }
    headers = {"X-TYPESENSE-API-KEY": TYPESENSE_API_KEY_HTTP, "Content-Type": "application/json"}
    try:
        cr = requests.post(nl_model_url, json=nl_payload, headers=headers, timeout=10)
        if cr.status_code not in (200, 201, 409):
            logger.warning(f"NL model creation returned {cr.status_code}: {cr.text}")
    except Exception as ex:
        logger.warning("Could not create NL model (will attempt search anyway): %s", ex)

    # 2) Perform search
    search_url = f"{typesense_base()}/collections/{COLLECTION_NAME}/documents/search"
    params = {"q": q_str, "nl_query": "true", "nl_model_id": NL_MODEL_ID, "query_by": query_by_param}
    if nl_debug:
        params["nl_query_debug"] = "true"
    if nl_prompt_cache_ttl is not None:
        params["nl_query_prompt_cache_ttl"] = str(nl_prompt_cache_ttl)

    try:
        r = requests.get(search_url, headers={"X-TYPESENSE-API-KEY": TYPESENSE_API_KEY_HTTP}, params=params, timeout=60)
        if r.status_code != 200:
            logger.error(f"Typesense NLS API error: {r.status_code} {r.text}")
            raise HTTPException(status_code=r.status_code, detail=r.text)

        ts_resp = r.json()
        parsed = ts_resp.get("parsed_nl_query")
        hits = ts_resp.get("hits", [])
        products = [format_product(h.get("document", {}), locale="en") for h in hits[:50]]

        return {
            "success": True,
            "original_query": q_str,
            "parsed_nl_query": parsed,
            "results": products,
            "raw_typesense_response": ts_resp
        }

    except Exception as e:
        logger.exception("Error during natural language search:")
        raise HTTPException(status_code=500, detail=str(e))



# ============================================================================
# 3. ADVANCED SEARCH WITH FILTERS
# ============================================================================

@app.get("/api/v1/search")
def advanced_search(
    q: str = Query("*", description="Search query (* for all)"),
    locale: str = Query("en"),
    prefix: Optional[bool] = Query(False, description="Enable prefix matching"),
    infix: Optional[str] = Query("fallback", description="Enable infix search: fallback / off"),
    category: Optional[str] = Query(None, description="Filter by category name"),
    brand: Optional[str] = Query(None, description="Filter by brand name"),
    collection: Optional[str] = Query(None, description="Filter by collection name"),
    min_price: Optional[float] = Query(None, description="Min selling price"),
    max_price: Optional[float] = Query(None, description="Max selling price"),
    in_stock: Optional[bool] = Query(None, description="Only in-stock items"),
    sort_by: str = Query("_text_match:desc", description="Sort option: price_asc, price_desc, newest, relevance"),
    per_page: int = Query(15, ge=1, le=100),
    page: int = Query(1, ge=1)
):
    """
    🎯 Advanced search with filters and sorting
    
    Usage: GET /api/v1/search?q=fruit&category=Fruits&min_price=50&max_price=200&sort_by=price_asc
    
    Sort options: price_asc, price_desc, newest, relevance (default)
    """
    q_str = q.strip()
    locale_used = normalize_locale(locale)
    
    
    # Build filter_by clause
    filters = []
    if category:
        filters.append(f"category_name:={category}")
    if brand:
        filters.append(f"brand_name:={brand}")
    if collection:
        filters.append(f"collection_name:={collection}")
    if min_price is not None:
        filters.append(f"selling_price:>={min_price}")
    if max_price is not None:
        filters.append(f"selling_price:<={max_price}")
    if in_stock:
        filters.append("is_available:=true")
    
    filter_by = " && ".join(filters) if filters else None
    
    # Map sort options
    sort_mapping = {
        "price_asc": "selling_price:asc",
        "price_desc": "selling_price:desc",
        "newest": "created_at:desc",
        "relevance": "_text_match:desc",
    }
    typesense_sort = sort_mapping.get(sort_by, "_text_match:desc")
    
    query_by = "name,name_hi,display_alias,display_alias_hi,description,description_hi,tags,tags_hi,brand_name,brand_name_hi,category_name,category_name_hi"
    weights = "7,8,6,6,3,3,4,4,5,5,4,4" if locale_used == "hi" else "8,7,6,6,3,3,4,4,5,5,4,4"
    
    search_params = {
        "q": q_str,
        "query_by": query_by,
        "query_by_weights": weights,
        "per_page": per_page,
        "page": page,
        "sort_by": typesense_sort,
        "facet_by": "category_name,brand_name,collection_name",
        "max_facet_values": 20,
        "include_fields": "id,product_id,variant_id,name,name_hi,description,description_hi,display_alias,display_alias_hi,brand_name,brand_name_hi,category_name,category_name_hi,collection_name,collection_name_hi,variant_name,variant_name_hi,selling_price,mrp,available_qty,thumbnail_image,photos,tags,tags_hi,is_available,is_active,sku,created_at",
        "num_typos": 1,
        "prefix": prefix,
        "infix": infix,
        "prioritize_exact_match": True,
    }
    
    if filter_by:
        search_params["filter_by"] = filter_by
    
    try:
        results = typesense_client.collections[COLLECTION_NAME].documents.search(search_params)
        
        products = [
            format_product(h["document"], locale_used)
            for h in results.get("hits", [])
        ]
        
        # Format facets
        facets_data = {}
        for facet in results.get("facets", []):
            facets_data[facet["field_name"]] = [
                {"value": c["value"], "count": c["count"]}
                for c in facet.get("counts", [])
            ]
        
        payload = {
            "products": products,
            "facets": facets_data,
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total": results.get("found", 0),
                "total_pages": (results.get("found", 0) + per_page - 1) // per_page,
            },
            "meta": {
                "query": q_str,
                "locale": locale_used,
                "filters_applied": {
                    "category": category,
                    "brand": brand,
                    "collection": collection,
                    "price_range": [min_price, max_price],
                    "in_stock": in_stock,
                },
                "sort_by": sort_by,
                "search_time_ms": results.get("search_time_ms", 0)
            }
        }
        
        return payload
    
    except Exception as e:
        logger.exception(f"Search error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# 4. GROUP BY (Deduplicated Products)
# ============================================================================

@app.get("/api/v1/products/grouped")
def search_grouped_products(
    q: str = Query("*"),
    locale: str = Query("en"),
    per_page: int = Query(15, ge=1, le=50)
):
    """
    📦 Deduplicated search - One result per product (groups variants)
    
    Usage: GET /api/v1/products/grouped?q=pomegranate
    
    Shows only 1 variant per product_id, with variant count
    """
    q_str = q.strip()
    locale_used = normalize_locale(locale)
    
    try:
        results = typesense_client.collections[COLLECTION_NAME].documents.search({
            "q": q_str,
            "query_by": "name,name_hi,display_alias,display_alias_hi,tags,tags_hi",
            "group_by": "product_id",
            "group_limit": 1,  # Show only 1 variant per product
            "per_page": per_page,
            "include_fields": "id,product_id,name,name_hi,display_alias,display_alias_hi,selling_price,mrp,thumbnail_image,category_name,category_name_hi,available_qty,is_available",
        })
        
        products = []
        for group in results.get("grouped_hits", []):
            hits = group.get("hits", [])
            if hits:
                doc = hits[0]["document"]
                products.append({
                    "product_id": group.get("group_key", [None])[0],
                    "variant_count": group.get("found", 1),
                    "name": doc.get("name_hi" if locale_used == "hi" else "name"),
                    "display_alias": doc.get("display_alias_hi" if locale_used == "hi" else "display_alias"),
                    "category": doc.get("category_name_hi" if locale_used == "hi" else "category_name"),
                    "price": {
                        "selling": doc.get("selling_price"),
                        "mrp": doc.get("mrp"),
                    },
                    "image": doc.get("thumbnail_image"),
                    "in_stock": doc.get("is_available", False),
                })
        
        payload = {
            "products": products,
            "meta": {
                "total_products": results.get("found", 0),
                "query": q_str,
                "locale": locale_used,
            }
        }
        
        return payload
    
    except Exception as e:
        logger.exception(f"Grouped search error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# 5. GET PRODUCT BY ID (with variants)
# ============================================================================

@app.get("/api/v1/products/{product_id}")
def get_product_details(
    product_id: str,
    locale: str = Query("en")
):
    """
    📋 Get product details with all variants
    
    Usage: GET /api/v1/products/P022?locale=hi
    """
    locale_used = normalize_locale(locale)
    
    try:
        # Search for all variants of this product
        results = typesense_client.collections[COLLECTION_NAME].documents.search({
            "q": "*",
            "filter_by": f"product_id:={product_id}",
            "per_page": 50,
        })
        
        if not results.get("hits"):
            raise HTTPException(status_code=404, detail="Product not found")
        
        variants = [
            format_product(h["document"], locale_used)
            for h in results.get("hits", [])
        ]
        
        # Get base product info from first variant
        base = variants[0]
        
        return {
            "product": {
                "product_id": product_id,
                "name": base["name"],
                "description": base["description"],
                "brand": base["brand"],
                "category": base["category"],
                "collection": base["collection"],
                "images": base["images"],
                "tags": base["tags"],
            },
            "variants": variants,
            "variant_count": len(variants),
            "locale": locale_used
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Get product error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# HEALTH CHECK
# ============================================================================

@app.get("/health")
def health_check():
    """Simple server health check"""
    return {"status": "ok", "timestamp": datetime.now().isoformat()}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server1:app", host="0.0.0.0", port=3000, reload=True)