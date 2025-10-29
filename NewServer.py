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

from fastapi import APIRouter, Body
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
COLLECTION_NAME = "personal_facility_products3"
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
    "connection_timeout_seconds": 10,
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
        "display_alias": doc.get("display_alias") ,
        "brand": doc.get( "brand_name") ,
        "category": doc.get( "category_name") ,
        "collection":  doc.get("collection_name"),
        "variant": doc.get("variant_name"),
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
        "tags":  doc.get("tags", []),
        "is_active": doc.get("is_active", False),
    }

# ============================================================================
# 1. COMBINED SEARCH WITH FILTERS
# ============================================================================


@app.get("/api/v2/combined_search")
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
        query_by_fields = "name,name_hi,tags"
        weights = "6,7,3" if locale_used == "hi" else "7,6,3"

        ac_results = typesense_client.collections[COLLECTION_NAME].documents.search({
            "q": q_str,
            "query_by": query_by_fields,
            "query_by_weights": weights,
            "per_page": suggest_limit,
            "include_fields": "id,product_id,name,name_hi,display_alias,thumbnail_image,category_name",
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
            category = doc.get("category_name")
            suggestions.append({
                "id": doc.get("id"),
                "product_id": doc.get("product_id"),
                "text": display_name,
                "category": category,
                "image": doc.get("thumbnail_image"),
            })

    except Exception as e:
        logger.exception("Autocomplete sub-query failed: %s", e)

    # --- 2) Typesense NLS call (LLM-powered search) ---
    search_url = f"{typesense_base()}/collections/{COLLECTION_NAME}/documents/search"
    params = {
        "q": q_str,
        "nl_query": "true",
        "nl_model_id": NL_MODEL_ID,       # use existing model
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
        products = [format_product(h.get("document", {}), locale=locale_used) for h in hits[:limit]]

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error during natural language search:")
        raise HTTPException(status_code=500, detail=str(e))

    # --- 3) Merge / dedupe suggestions + NLS results ---
    seen_product_ids = set()
    merged_products = []

    for p in products:
        pid = p.get("product_id") or p.get("id")
        if pid and pid not in seen_product_ids:
            merged_products.append(p)
            seen_product_ids.add(pid)

    for s in suggestions:
        pid = s.get("product_id") or s.get("id")
        if pid and pid not in seen_product_ids:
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
# 2. AUTOCOMPLETE ENDPOINT
# ============================================================================

@app.get("/api/v2/autocomplete")
def autocomplete(
    q: str = Query(..., min_length=1, description="Search query"),
    locale: str = Query("en", description="Language locale (en/hi)"),
    prefix: Optional[bool] = Query(True, description="Prefix match toggle for autocomplete"),
    infix: Optional[str] = Query("off", description="Infix mode: fallback / off"),
    limit: int = Query(5, ge=1, le=10, description="Max suggestions")
):
    """
    🔍 Autocomplete endpoint:
    1️⃣ Live product autocomplete from Typesense.
    2️⃣ Popular query suggestions from Analytics API.
    """

    q_str = q.strip()
    if len(q_str) < 2:
        return {"suggestions": []}

    locale_used = normalize_locale(locale)
    query_by = "name,name_hi,tags"
    weights = "6,7,3" if locale_used == "hi" else "7,6,3"

    try:
        # ✅ 1. Autocomplete Search from Typesense
        results = typesense_client.collections[COLLECTION_NAME].documents.search({
            "q": q_str,
            "query_by": query_by,
            "query_by_weights": weights,
            "per_page": limit,
            "include_fields": "id,product_id,name,name_hi,display_alias,thumbnail_image,category_name",
            "num_typos": 0,
            "prefix": prefix,
            "infix": infix,
            "limit_hits": limit,
            "exhaustive": False,
            "enable_analytics": True,  # 👈 Logs searches automatically
        })

        # ✅ 2. Format suggestions
        suggestions = []
        for hit in results.get("hits", []):
            doc = hit.get("document", {})
            display_name = (
                doc.get("name_hi" if locale_used == "hi" else "name")
                or doc.get("name")
                or doc.get("name_hi")
            )
            suggestions.append({
                "id": doc.get("id"),
                "product_id": doc.get("product_id"),
                "text": display_name,
                "category": doc.get("category_name"),
                "image": doc.get("thumbnail_image"),
                "text_match_info": hit.get("text_match_info", {})
            })

        response = {
            "query": q_str,
            "locale": locale_used,
            "suggestions": suggestions
        }

        # ✅ 3. Fetch Popular Queries (Analytics API)
        try:
            analytics_url = "https://n8u09ypfkmqwjs6xp-1.a1.typesense.net/analytics/rules/search_suggestions"
            headers = {
                "X-TYPESENSE-API-KEY": TYPESENSE_API_ADMIN_KEY_HTTP,
                "Content-Type": "application/json"
            }
            payload = {"query": q_str, "num_suggestions": 5}

            pop_res = requests.post(analytics_url, headers=headers, json=payload)
            if pop_res.status_code == 200:
                pop_data = pop_res.json()
                if "popular_queries" in pop_data:
                    response["popular_queries"] = [
                q["query"] if isinstance(q, dict) else q for q in pop_data["popular_queries"]
                    ]
            else:
                logger.warning(f"Analytics API error {pop_res.status_code}: {pop_res.text}")

        except Exception as pop_err:
            logger.warning(f"Popular query fetch failed: {pop_err}")

        return response

    except Exception as e:
        logger.exception(f"Autocomplete error: {e}")
        return {"suggestions": [], "error": str(e)}



# ============================================================================
# 3. MULTI-SEARCH ENDPOINT (Federated Search)
# ============================================================================

@app.get("/api/v2/multi-search")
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
        "description", "description_hi",
        "tags",
        "brand_name"
    ]
    if locale_used == "hi":
        weights = [3, 6, 2, 5, 3, 3]
    else:
        weights = [6, 3, 5, 2, 3, 3]

    include_fields = ",".join([
        "id", "product_id", "variant_id",
        "name", "name_hi",
        "description", "description_hi",
        "display_alias", 
        "brand_name", 
        "category_name",
        "collection_name",
        "variant_name", 
        "selling_price", "mrp",
        "available_qty", "is_available", "is_active",
        "thumbnail_image", "photos",
        "tags", "sku"
    ])

    multi_search_params = {
        "searches": [
            # Search 1: Autocomplete (prefix, fast)
            {
                "collection": COLLECTION_NAME,
                "q": q_str,
                "query_by": "name,name_hi,tags",
                "query_by_weights": "5,5,4",
                "prefix": True,
                "per_page": 5,
                "num_typos": 0,
                "include_fields": "id,product_id,name,name_hi,thumbnail_image,category_name",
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
                    h["document"].get("category_name")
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
                "display_alias": doc.get("display_alias"),
                "brand_name": doc.get("brand_name"),
                "category_name": doc.get("category_name"),
                "collection_name":doc.get("collection_name"),
                "price": {
                    "mrp": doc.get("mrp"),
                    "selling": doc.get("selling_price"),
                },
                "images": {
                    "thumbnail": doc.get("thumbnail_image"),
                    "photos": doc.get("photos", []),
                },
                "tags": doc.get("tags"),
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
# 4. NATURAL LANGUAGE SEARCH (Gemini + Typesense NL)
# ========================================================================

@app.get("/api/v2/natural-search")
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

    # -----------------------------
    # Perform NL search using existing model
    # -----------------------------
    search_url = f"{typesense_base()}/collections/{COLLECTION_NAME}/documents/search"
    params = {
        "q": q_str,
        "nl_query": "true",
        "nl_model_id": NL_MODEL_ID,  # Use the existing model
        "query_by": query_by_param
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
#  5.ADVANCED SEARCH FOR CART RECOMMENDATIONS
# ============================================================================


@app.post("/api/v2/recommendations")
def get_recommendations(
    cart_items: List[str] = Body(..., embed=True, description="List of product names currently in the user's cart"),
    limit: int = Query(10, description="Maximum number of recommendations to return")
):
    if not cart_items:
        raise HTTPException(status_code=400, detail="Cart items required")

    try:
        combined_query = " ".join(cart_items).strip()
        cart_item_lower = {c.lower() for c in cart_items}

        headers = {"X-TYPESENSE-API-KEY": TYPESENSE_API_KEY_HTTP}
        search_url = f"{typesense_base()}/collections/{COLLECTION_NAME}/documents/search"

        # Helper: resolve name -> id (for exclusion)
        def resolve_name_to_id(name: str) -> str:
            try:
                r = requests.get(
                    f"{typesense_base()}/collections/{COLLECTION_NAME}/documents/search",
                    headers=headers,
                    params={"q": name, "query_by": "name", "per_page": 1},
                    timeout=6,
                )
                if r.status_code == 200:
                    hits = r.json().get("hits", [])
                    if hits:
                        return str(hits[0].get("document", {}).get("id"))
            except Exception:
                logger.exception("resolve_name_to_id failed for: %s", name)
            return None

        # Resolve cart ids for exclusion
        cart_ids = set()
        for c in cart_items:
            rid = resolve_name_to_id(c)
            if rid:
                cart_ids.add(rid)

        # ----------------------------
        # STAGE 1: LLM-assisted interpretation
        # ----------------------------
        params_stage1 = {
            "q": combined_query,
            "query_by": "name,description,category_name,tags",
            "per_page": max(limit * 2, 20),
            "nl_query": "true",
            "nl_model_id": "gemini-model2",
            "prioritize_exact_match": "false",
            "nlp_config": json.dumps({"temperature": 0.3}),
        }

        response1 = requests.get(search_url, headers=headers, params=params_stage1, timeout=30)
        if response1.status_code != 200:
            logger.error(f"Typesense error stage1 {response1.status_code}: {response1.text}")
            raise HTTPException(status_code=response1.status_code, detail=response1.text)

        ts_resp_stage1 = response1.json()
        parsed_nl_query = ts_resp_stage1.get("parsed_nl_query", {}) or {}
        generated_params = parsed_nl_query.get("generated_params", {}) or parsed_nl_query.get("augmented_params", {}) or {}

        suggested_q = generated_params.get("q") or ""
        model_suggested_filter = generated_params.get("filter_by", "")
        reason_text = generated_params.get("reason", "")

               # ----------------------------
        # STAGE 1.5: Extract complementary items from reason (EXCLUDE cart items)
        # ----------------------------
        complementary_terms = []
        if reason_text:
            # capture possible product-related words
            matches = re.findall(r"\b([A-Za-z]+)\b", reason_text)
            common_stopwords = {
                "the", "is", "for", "like", "or", "and", "i", "should",
                "recommend", "items", "complementary", "will", "user",
                "looking", "recommendation", "recommendations"
            }
            complementary_terms = [
                w.lower()
                for w in matches
                if w.lower() not in common_stopwords
            ]

        # 🔹 Remove cart-related words (brand + product names) from complementary list
        cart_words = set()
        for item in cart_items:
            words = re.findall(r"\b([A-Za-z]+)\b", item.lower())
            cart_words.update(words)

        extracted_keywords = [
            w for w in complementary_terms
            if w not in cart_words and len(w) > 2
        ]

        # remove duplicates while preserving order
        seen = set()
        filtered_keywords = []
        for w in extracted_keywords:
            if w not in seen:
                filtered_keywords.append(w)
                seen.add(w)

        extracted_query = ", ".join(filtered_keywords[:8]) if filtered_keywords else None

        # Use complementary keywords if available; otherwise fallback to LLM q
        refined_query = extracted_query or suggested_q or combined_query
        
        # ----------------------------
        # STAGE 1.6: Final cleanup of complementary keywords
        # ----------------------------
        noise_words = {
            "these", "are", "commonly", "consumed", "with", "filter", "ensure",
            "relevant", "specific", "product", "the", "and", "for", "like",
            "recommend", "items", "complementary", "will", "user", "looking"
        }

        # remove noisy and duplicate words
        final_keywords = []
        seen = set()
        for w in extracted_keywords:
            if w not in noise_words and len(w) > 2 and w not in seen:
                final_keywords.append(w)
                seen.add(w)

        # ✅ Final meaningful complementary words only
        # (tea, coffee, sugar, biscuits)
        extracted_complementary_keywords = final_keywords[:8]

        # ✅ Join with comma for readable log but use OR logic for Typesense
        final_used_query = " ".join(extracted_complementary_keywords)


        # ----------------------------
        # STAGE 2: Actual search using refined query
        # ----------------------------
        exclusion_clauses = []
        for cid in cart_ids:
            exclusion_clauses.append(f"id:!=`{cid}`")
        filter_by_exclude = " && ".join(exclusion_clauses) if exclusion_clauses else None

        params_stage2 = {
            "q": refined_query,
            "query_by": "name,category_name,tags",
            "include_fields": "id,product_id,name,name_hi,display_alias,thumbnail_image,category_name,brand_name,price",
            "num_typos": 0,
            "prefix": True,
            "infix": "fallback",
            "per_page": max(limit * 4, 40),
            "prioritize_exact_match": "false"
        }
        if filter_by_exclude:
            params_stage2["filter_by"] = filter_by_exclude

        response2 = requests.get(search_url, headers=headers, params=params_stage2, timeout=30)
        if response2.status_code != 200:
            logger.error(f"Typesense error stage2 {response2.status_code}: {response2.text}")
            raise HTTPException(status_code=response2.status_code, detail=response2.text)

        ts_resp_final = response2.json()
        hits = ts_resp_final.get("hits", []) or []

        # ----------------------------
        # STAGE 3: Server-side deduping & filtering
        # ----------------------------
        unique_results = []
        seen_ids = set()
        normalized_cart_names = {"".join(ch.lower() if ch.isalnum() else " " for ch in c).strip() for c in cart_items}

        for h in hits:
            doc = h.get("document", {}) or {}
            doc_id = str(doc.get("id")) if doc.get("id") is not None else None
            doc_name_raw = doc.get("name", "") or ""
            doc_name_norm = "".join(ch.lower() if ch.isalnum() else " " for ch in doc_name_raw).strip()

            if doc_id and doc_id in cart_ids:
                continue
            if doc_name_norm in normalized_cart_names or doc_name_raw.lower() in cart_item_lower:
                continue
            if not doc.get("is_active", True) or not doc.get("is_available", True):
                continue
            if doc_id:
                if doc_id in seen_ids:
                    continue
                seen_ids.add(doc_id)
            else:
                if doc_name_norm in seen_ids:
                    continue
                seen_ids.add(doc_name_norm)

            unique_results.append(doc)
            if len(unique_results) >= limit:
                break

        # ----------------------------
        # Final response
        # ----------------------------
        return {
            "success": True,
            "cart_items": cart_items,
            "query": combined_query,
            "suggested_q_from_nl_model": suggested_q,
            "model_suggested_filter_in_nl": model_suggested_filter,
            "extracted_complementary_keywords": extracted_keywords,
            "final_used_query": refined_query,
            "recommended_count": len(unique_results),
            "recommendations": [format_product(d) for d in unique_results],
            "parsed_nl_query": parsed_nl_query
        }

    except Exception as e:
        logger.exception("Error fetching recommendations:")
        raise HTTPException(status_code=500, detail=str(e))




# ============================================================================
# 6. ADVANCED SEARCH WITH FILTERS
# ============================================================================

@app.get("/api/v2/search")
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
    
    query_by = "name,name_hi,description,description_hi,tags,brand_name,category_name"
    weights = "7,8,3,4,4,5,4" if locale_used == "hi" else "8,7,4,3,4,5,4"
    
    search_params = {
        "q": q_str,
        "query_by": query_by,
        "query_by_weights": weights,
        "per_page": per_page,
        "page": page,
        "sort_by": typesense_sort,
        "facet_by": "category_name,brand_name,collection_name",
        "max_facet_values": 20,
        "include_fields": "id,product_id,variant_id,name,name_hi,description,description_hi,display_alias,brand_name,category_name,collection_name,variant_name,selling_price,mrp,available_qty,thumbnail_image,photos,tags,is_available,is_active,sku,created_at",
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
# 7. GROUP BY (Deduplicated Products)
# ============================================================================

@app.get("/api/v2/products/grouped")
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
            "query_by": "name,name_hi,tags",
            "group_by": "product_id",
            "group_limit": 1,  # Show only 1 variant per product
            "per_page": per_page,
            "include_fields": "id,product_id,name,name_hi,selling_price,mrp,thumbnail_image,category_name,available_qty,is_available",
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
                    "display_alias": doc.get( "display_alias"),
                    "category": doc.get( "category_name"),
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
# 8. GET PRODUCT BY ID (with variants)
# ============================================================================

@app.get("/api/v2/products/{product_id}")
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
    uvicorn.run("NewServer:app", host="0.0.0.0", port=3000, reload=True)