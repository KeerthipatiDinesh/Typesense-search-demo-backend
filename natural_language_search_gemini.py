import os
import traceback
import requests
from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
import logging

load_dotenv()

TYPESENSE_HOST = os.getenv("TYPESENSE_HOST_PERSONAL")
TYPESENSE_PORT = os.getenv("TYPESENSE_PORT_PERSONAL", "")
TYPESENSE_PROTOCOL = os.getenv("TYPESENSE_PROTOCOL_PERSONAL", "http")
TYPESENSE_SEARCH_KEY = os.getenv("TYPESENSE_SEARCH_KEY_PERSONAL")
TYPESENSE_COLLECTION = os.getenv("TYPESENSE_COLLECTION", "personal_facility_products1")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
NL_MODEL_ID = os.getenv("TYPESENSE_NL_MODEL_ID", "gemini-model")  # stable id

# default query_by that matches your schema (no newline)
DEFAULT_QUERY_BY = os.getenv("TYPESENSE_QUERY_BY", "name,description,category_name")

# Logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

app = FastAPI(title="Natural Language Search API (Typesense + Gemini)")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

def typesense_base():
    # omit :port when port is empty or standard 443 with https
    if not TYPESENSE_PORT:
        return f"{TYPESENSE_PROTOCOL}://{TYPESENSE_HOST}"
    return f"{TYPESENSE_PROTOCOL}://{TYPESENSE_HOST}:{TYPESENSE_PORT}"

def sanitize_query_by(qby: str) -> str:
    # remove newlines, tabs and extra whitespace; join non-empty tokens
    return ",".join([tok.strip() for tok in qby.split(",") if tok and tok.strip()])

@app.get("/natural-search")
async def natural_language_search(
    q: str = Query(..., description="User's natural language query"),
    query_by: str | None = Query(None, description="Optional override for query_by (comma-separated fields)"),
    nl_debug: bool = Query(False, description="Set true to enable nl_query_debug")
):
    try:
        logging.info(f"🔎 Received query: {q}")

        # 1) Ensure NL model exists (safe to call repeatedly; ignore 409)
        nl_model_url = f"{typesense_base()}/nl_search_models"
        nl_payload = {
            "id": NL_MODEL_ID,
            "model_name": "google/gemini-2.5-flash",
            "api_key": GEMINI_API_KEY,
            "max_bytes": 16000,
            "temperature": 0.0
        }
        headers = {
            "X-TYPESENSE-API-KEY": TYPESENSE_SEARCH_KEY,
            "Content-Type": "application/json"
        }
        try:
            cr = requests.post(nl_model_url, json=nl_payload, headers=headers, timeout=10)
            if cr.status_code not in (200, 201, 409):
                logging.warning(f"NL model creation returned {cr.status_code}: {cr.text}")
        except Exception as ex:
            logging.warning("Could not create NL model (will attempt search anyway): %s", ex)

        # sanitize query_by (prefer client override if provided)
        raw_qby = query_by if query_by is not None else DEFAULT_QUERY_BY
        query_by_param = sanitize_query_by(raw_qby)
        if not query_by_param:
            # fallback to safe default
            query_by_param = "name,description"

        # 2) Perform the natural-language search via the regular search endpoint
        search_url = f"{typesense_base()}/collections/{TYPESENSE_COLLECTION}/documents/search"
        params = {
            "q": q,
            "nl_query": "true",
            "nl_model_id": NL_MODEL_ID,
            "query_by": query_by_param
        }
        if nl_debug:
            params["nl_query_debug"] = "true"

        # log exact params to help debug stray newlines
        logging.info("Typesense search_url=%s params=%s", search_url, params)

        r = requests.get(search_url, headers={"X-TYPESENSE-API-KEY": TYPESENSE_SEARCH_KEY}, params=params, timeout=20)

        if r.status_code != 200:
            logging.error(f"❌ Typesense search API error: {r.status_code} {r.text}")
            # return Typesense error to caller (or wrap differently)
            raise HTTPException(status_code=r.status_code, detail=r.text)

        response = r.json()
        logging.info(f"✅ Typesense responded successfully for query: {q}")

        parsed = response.get("parsed_nl_query")
        hits = response.get("hits", [])

        results = []
        for hit in hits[:10]:
            doc = hit.get("document", {}) or {}
            results.append({
                "id": doc.get("id"),
                "name": doc.get("name"),
                "price": doc.get("selling_price") or doc.get("price"),
                "category": doc.get("category_name"),
                "score": hit.get("text_match", 0)
            })

        return {
            "success": True,
            "original_query": q,
            "parsed_nl_query": parsed,
            "results": results,
            "raw_typesense_response": response
        }

    except HTTPException:
        raise
    except Exception as e:
        logging.error("❌ Error during natural language search:")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=3000, log_level="debug")
