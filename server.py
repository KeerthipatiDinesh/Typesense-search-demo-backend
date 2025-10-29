import os
import json
import re
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Query, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import logging
import typesense
import redis
import urllib3

# Load .env
load_dotenv()

# Logging setup
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("server")

# Disable InsecureRequestWarning if needed
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# App init
app = FastAPI(title="Typesense + Redis Search API (FastAPI port of server.js)")

origins = [
    "http://localhost:5173",  # Vite dev server
    "http://localhost:3000",  # optional, if using CRA or proxy
    # add your production domain here, e.g. "https://app.example.com"
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,          # or ["*"] for quick dev (not recommended for prod)
    allow_credentials=True,         # needed if you use cookies / credentials
    allow_methods=["GET","POST","PUT","DELETE","OPTIONS"],
    allow_headers=["*"],
    expose_headers=["*"],
)
# Environment / config
PORT = int(os.getenv("PORT", 3000))
REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
TYPESENSE_HOST_PERSONAL = os.getenv("TYPESENSE_HOST_PERSONAL")
TYPESENSE_PORT_PERSONAL = int(os.getenv("TYPESENSE_PORT_PERSONAL", 443))
TYPESENSE_PROTOCOL_PERSONAL = os.getenv("TYPESENSE_PROTOCOL_PERSONAL", "https")
TYPESENSE_SEARCH_KEY_PERSONAL = os.getenv("TYPESENSE_SEARCH_KEY_PERSONAL")

COLLECTION_NAME = "personal_facility_products1"

# Redis client (sync)
try:
    redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, socket_connect_timeout=5, decode_responses=True)
    _ = redis_client.ping()
    logger.info("✅ Redis connected")
except Exception as e:
    logger.exception("❌ Redis error: %s", e)
    # still create an object but operations will fail
    redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)

# Typesense client
typesense_client = typesense.Client(
    {
        "nodes": [
            {
                "host": TYPESENSE_HOST_PERSONAL,
                "port": TYPESENSE_PORT_PERSONAL,
                "protocol": TYPESENSE_PROTOCOL_PERSONAL,
            }
        ],
        "api_key": TYPESENSE_SEARCH_KEY_PERSONAL,
        "connection_timeout_seconds": 5,
        "num_retries": 2,
    }
)


# -------------------------
# Utility functions
# -------------------------
def detect_script(text: Optional[str]) -> str:
    if not text:
        return "en"
    # Devanagari (Hindi)
    if re.search(r"[\u0900-\u097F\u1CD0-\u1CFF\uA8E0-\uA8FF]", text):
        return "hi"
    # Telugu
    if re.search(r"[\u0C00-\u0C7F]", text):
        return "te"
    # Kannada
    if re.search(r"[\u0C80-\u0CFF]", text):
        return "kn"
    # Latin
    if re.search(r"[A-Za-z]", text):
        return "en"
    return "en"


def normalize_locale(loc: Optional[str]) -> str:
    if not loc:
        return "en"
    l = str(loc).strip().lower()
    if l in ("en", "hi", "te", "kn"):
        return l
    return "en"


def get_cached_result(cache_key: str):
    try:
        cached = redis_client.get(cache_key)
        if cached:
            logger.info("⚡ Cache HIT: %s", cache_key)
            return json.loads(cached)
        else:
            logger.info("⚡ Cache MISS: %s", cache_key)
    except Exception as exc:
        logger.warning("Redis get failed: %s", exc)
    return None


def set_cache(cache_key: str, data, ttl: int = 300):
    try:
        redis_client.set(cache_key, json.dumps(data), ex=ttl)
        logger.info("💾 Cached key: %s (TTL: %ds)", cache_key, ttl)
    except Exception as exc:
        logger.warning("Redis set failed: %s", exc)


# -------------------------
# Endpoints
# -------------------------

@app.get("/health")
def health():
    return {"status": "ok", "redis": bool(redis_client.ping() if redis_client else False)}


@app.get("/fetch-products")
def fetch_products():
    """
    Fetch first 150 products (for testing)
    """
    try:
        resp = typesense_client.collections[COLLECTION_NAME].documents.search(
            {
                "q": "*",
                "query_by": "name",
                "per_page": 150,
            }
        )
        hits = resp.get("hits", [])
        results = [h.get("document", {}) for h in hits]
        return {"total": resp.get("found", 0), "results": results}
    except Exception as e:
        logger.exception("❌ Fetch products error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/home-products")
def home_products(per_page: int = Query(12, ge=1, le=100)):
    """
    Home products endpoint (revised)
    Returns canonical product fields including both languages.
    Cached per per_page.
    """
    per_page = max(1, min(100, int(per_page)))
    cache_key = f"home:per_page:{per_page}"

    cached = get_cached_result(cache_key)
    if cached:
        logger.info("⚡ Home cache hit (per_page=%d)", per_page)
        return JSONResponse(content=cached)

    query_by_fields = ["name", "name_hi", "display_alias", "tags"]
    weights = [5, 3, 4, 3]

    include_fields = ",".join(
        [
            "id",
            "name",
            "name_hi",
            "description",
            "description_hi",
            "display_alias",
            "display_alias_hi",
            "brand_name",
            "brand_name_hi",
            "category_name",
            "category_name_hi",
            "collection_name",
            "collection_name_hi",
            "selling_price",
            "thumbnail_image",
            "tags",
            "created_at",
        ]
    )

    try:
        search_results = typesense_client.collections[COLLECTION_NAME].documents.search(
            {
                "q": "*",
                "query_by": ",".join(query_by_fields),
                "query_by_weights": ",".join(map(str, weights)),
                "per_page": per_page,
                "include_fields": include_fields,
                "num_typos": 1,
                "limit_hits": 60,
                "exhaustive": False,
            }
        )

        hits = search_results.get("hits", [])
        results = []
        for h in hits:
            doc = h.get("document", {}) or {}
            results.append(
                {
                    "id": doc.get("id"),
                    "name": doc.get("name"),
                    "name_hi": doc.get("name_hi"),
                    "description": doc.get("description"),
                    "description_hi": doc.get("description_hi"),
                    "display_alias": doc.get("display_alias"),
                    "brand_name": doc.get("brand_name"),
                    "category_name": doc.get("category_name"),
                    "category_name_hi": doc.get("category_name_hi"),
                    "collection_name": doc.get("collection_name"),
                    "price": doc.get("selling_price") or doc.get("price") or None,
                    "thumbnail_image": doc.get("thumbnail_image"),
                    "created_at": doc.get("created_at"),
                    "score": h.get("text_match"),
                }
            )

        payload = {"meta": {"total": search_results.get("found", 0)}, "results": results}
        set_cache(cache_key, payload, ttl=300)
        logger.info("💡 Cached home products (per_page=%d)", per_page)
        return JSONResponse(content=payload)
    except Exception as e:
        logger.exception("❌ Typesense home-products error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/search-products")
def search_products(
    q: str = Query(..., min_length=1),
    locale: Optional[str] = Query(None),
    prefix: Optional[str] = Query("false"),
    infix: Optional[str] = Query("fallback"),
    category: Optional[str] = Query(None),
    per_page: int = Query(15, ge=1, le=100),
):
    """
    Locale-aware searching.
    Returns display-ready fields for convenience.
    """
    q_str = str(q).strip()
    if not q_str:
        raise HTTPException(status_code=400, detail="Query parameter q is required")

    requested_locale = normalize_locale(locale or "")
    script = detect_script(q_str)
    # choose locale: requested locale if provided else script detection
    locale_used = requested_locale or script or "en"

    prefix_enabled = str(prefix).lower() == "true"
    infix_mode = str(infix)  # Typesense accepts 'fallback' or 'none' depending on server version
    filter_category = category or None

    cache_key = f"search:{locale_used}:{q_str.lower()}"

    cached = get_cached_result(cache_key)
    if cached:
        logger.info('⚡ Cache hit for "%s" (locale=%s)', q_str, locale_used)
        return JSONResponse(content=cached)

    query_by_fields = ["name", "name_hi", "display_alias", "description", "description_hi", "tags", "tags_hi"]
    weights_en = [5, 2, 4, 3, 2, 3, 1]
    weights_hi = [2, 6, 3, 2, 3, 1, 3]
    weights = weights_hi if locale_used == "hi" else weights_en

    include_fields = ",".join(
        [
            "id",
            "name",
            "name_hi",
            "description",
            "description_hi",
            "display_alias",
            "display_alias_hi",
            "selling_price",
            "thumbnail_image",
            "brand_name",
            "brand_name_hi",
            "category_name",
            "category_name_hi",
            "tags",
        ]
    )

    try:
        search_params = {
            "q": q_str,
            "query_by": ",".join(query_by_fields),
            "query_by_weights": ",".join(map(str, weights)),
            "num_typos": 1,
            "per_page": per_page,
            "include_fields": include_fields,
            "prioritize_exact_match": True,
            "prioritize_token_position": True,
            "prefix": prefix_enabled,
            "infix": infix_mode,
            "limit_hits": 60,
            "exhaustive": False,
        }

        if filter_category:
            # exact match style similar to Typesense filter_by in JS
            search_params["filter_by"] = f"category_name:={filter_category}"

        search_results = typesense_client.collections[COLLECTION_NAME].documents.search(search_params)

        hits = search_results.get("hits", [])
        results = []
        for h in hits:
            doc = h.get("document", {}) or {}
            if locale_used == "hi":
                name = doc.get("name_hi") or doc.get("name")
                display_description = doc.get("description_hi") or doc.get("description")
                display_alias = doc.get("display_alias_hi") or doc.get("display_alias")
                display_category = doc.get("category_name_hi") or doc.get("category_name")
            else:
                name = doc.get("name") or doc.get("name_hi")
                display_description = doc.get("description") or doc.get("description_hi")
                display_alias = doc.get("display_alias") or doc.get("display_alias_hi")
                display_category = doc.get("category_name") or doc.get("category_name_hi")

            results.append(
                {
                    "id": doc.get("id"),
                    "name": name,
                    "display_description": display_description,
                    "display_alias": display_alias,
                    "category_name": display_category,
                    "price": doc.get("selling_price"),
                    "thumbnail_image": doc.get("thumbnail_image"),
                    "score": h.get("text_match"),
                }
            )

        payload = {"meta": {"total": search_results.get("found", 0), "localeUsed": locale_used}, "results": results}
        set_cache(cache_key, payload, ttl=300)
        logger.info('💡 Cached result for "%s" (locale=%s)', q_str, locale_used)
        return JSONResponse(content=payload)
    except Exception as e:
        logger.exception("❌ Typesense search error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


# If you want to run via `python server.py` (development)
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="0.0.0.0", port=PORT, reload=False)
