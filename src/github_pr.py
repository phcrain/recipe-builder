import base64
import json
from pyodide.http import pyfetch

RELAY_BASE_URL = "https://recipe-pr-relay.<your-subdomain>.workers.dev"

def slugify_recipe(title: str) -> str:
    chars = [c.lower() if c.isalnum() else "-" for c in title]
    slug = "".join(chars)
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug.strip("-")[:80] or "untitled-recipe"

async def request_device_code() -> dict:
    resp = await pyfetch(f"{RELAY_BASE_URL}/device/code", method="POST")
    return await resp.json()

async def poll_device_token(device_code: str) -> dict:
    resp = await pyfetch(
        f"{RELAY_BASE_URL}/device/token",
        method="POST",
        headers={"Content-Type": "application/json"},
        body=json.dumps({"device_code": device_code}),
    )
    return await resp.json()

async def submit_recipe_pr(token: str, title: str, docx_bytes: bytes, slug: str = "", notes: str = "") -> dict:
    final_slug = slugify_recipe(slug or title)
    payload = {
        "slug": final_slug,
        "title": title,
        "notes": notes,
        "docx_base64": base64.b64encode(docx_bytes).decode("ascii"),
    }
    resp = await pyfetch(
        f"{RELAY_BASE_URL}/pr",
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        body=json.dumps(payload),
    )
    data = await resp.json()
    data["_status"] = resp.status
    return data