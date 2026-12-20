import base64
import json
from pyodide.http import pyfetch

RELAY_BASE_URL = "https://recipe-pr-relay.p-crain.workers.dev"


def copy_to_clipboard(text: str) -> None:
    try:
        import js

        escaped = json.dumps(text)
        js.eval(
            f"""
            (() => {{
              const val = {escaped};
              if (navigator.clipboard && navigator.clipboard.writeText) {{
                navigator.clipboard.writeText(val).catch(() => {{}});
              }} else {{
                const ta = document.createElement("textarea");
                ta.value = val;
                ta.style.position = "fixed";
                ta.style.opacity = "0";
                document.body.appendChild(ta);
                ta.select();
                document.execCommand("copy");
                document.body.removeChild(ta);
              }}
            }})();
            """
        )
    except Exception:
        pass


def slugify_recipe(title: str) -> str:
    chars = [c.lower() if c.isalnum() else "-" for c in title]
    slug = "".join(chars)
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug.strip("-")[:80] or "untitled-recipe"


async def _post_json(url: str, payload: dict | None = None, headers: dict | None = None) -> dict:
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)

    resp = await pyfetch(
        url,
        method="POST",
        headers=req_headers,
        body=json.dumps(payload if payload is not None else {}),
    )
    raw_text = await resp.string()
    try:
        data = json.loads(raw_text) if raw_text else {}
    except Exception:
        data = {"error": raw_text or f"Non-JSON response (HTTP {resp.status})"}

    if not isinstance(data, dict):
        data = {"data": data}
    data["_status"] = resp.status
    return data


async def request_device_code() -> dict:
    return await _post_json(f"{RELAY_BASE_URL}/device/code")


async def poll_device_token(device_code: str) -> dict:
    return await _post_json(
        f"{RELAY_BASE_URL}/device/token",
        payload={"device_code": device_code},
    )


async def submit_recipe_pr(
    token: str, title: str, docx_bytes: bytes, slug: str = "", notes: str = ""
) -> dict:
    final_slug = slugify_recipe(slug or title)
    payload = {
        "slug": final_slug,
        "title": title,
        "notes": notes,
        "docx_base64": base64.b64encode(docx_bytes).decode("ascii"),
    }
    return await _post_json(
        f"{RELAY_BASE_URL}/pr",
        payload=payload,
        headers={"Authorization": f"Bearer {token}"},
    )