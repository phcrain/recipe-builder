import asyncio
import re
from pathlib import Path
from shiny import reactive, render, ui
from shiny.types import SilentException
from src.builder import build_recipe
from src.config import DOCX_MIME
from src.github_pr import slugify_recipe, submit_recipe_pr
from src.ui import pr_panel_ui
from src.helpers import (
    hm_from_minutes,
    minutes_from_hm,
    normalize_hm,
    normalize_yield,
)


# Image fetching (works in the browser via Pyodide, and locally via urllib)
async def fetch_bytes(url):
    try:
        from pyodide.http import pyfetch  # only exists inside the browser
    except ImportError:
        import urllib.request

        def get():
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.read()

        return await asyncio.to_thread(get)

    resp = await pyfetch(url)
    if not resp.ok:
        raise RuntimeError(f"the server answered HTTP {resp.status}")
    return await resp.bytes()


def app_server(input, output, session):
    doc_bytes = reactive.Value(None)
    doc_name = reactive.Value("Recipe.docx")
    doc_title = reactive.Value("")

    pr_result = reactive.Value(None)
    pr_busy = reactive.Value(False)
    show_pr = reactive.Value(False)  # the publish panel appears with the first document

    # GitHub login runs in the browser (src/gh_auth_js.py) and reports its state
    # as input.gh_auth(): {"status": "idle" | "requesting" | "waiting" |
    # "connected" | "error", ...}
    @reactive.calc
    def gh_state():
        try:
            return input.gh_auth() or {"status": "idle"}
        except SilentException:  # nothing reported yet
            return {"status": "idle"}

    @reactive.calc
    def gh_token():
        s = gh_state()
        return s.get("token") if s.get("status") == "connected" else None

    custom_total = reactive.Value(False)  # True once the user edits Total by hand

    def peek(value):
        with reactive.isolate():
            return value.get()

    def minutes(prefix):
        return minutes_from_hm(input[f"{prefix}_h"](), input[f"{prefix}_m"]())

    def auto_total():
        return minutes("prep") + minutes("cook")

    def set_total(n):
        h, m = hm_from_minutes(n)
        ui.update_numeric("total_h", value=h)
        ui.update_numeric("total_m", value=m)

    def yield_values():
        return normalize_yield(input.yield_low(), input.yield_high(), input.yield_range())

    # Keep every hours/minutes pair valid (whole numbers, minutes < 60)
    def keep_valid(prefix):
        hid, mid = f"{prefix}_h", f"{prefix}_m"

        @reactive.effect
        def _():
            h, m = input[hid](), input[mid]()
            new_h, new_m = normalize_hm(h, m)
            if new_h is not None and new_h != h:
                ui.update_numeric(hid, value=new_h)
            if new_m is not None and new_m != m:
                ui.update_numeric(mid, value=new_m)

    for prefix in ("prep", "cook", "total"):
        keep_valid(prefix)

    # Total follows prep + cook until the user changes it themselves
    @reactive.effect
    def _detect_custom_total():
        total = minutes("total")
        with reactive.isolate():
            auto = auto_total()
        custom_total.set(total != auto)

    @reactive.effect
    def _follow_prep_and_cook():
        auto = auto_total()
        with reactive.isolate():
            if custom_total.get():
                if minutes("total") == auto:
                    custom_total.set(False)
                return
        set_total(auto)

    @reactive.effect
    @reactive.event(input.reset_total)
    def _reset_total():
        set_total(auto_total())
        custom_total.set(False)

    @render.text
    def total_status():
        return "Custom total (edited by hand)." if custom_total.get() else "Auto: prep + cook."

    # Yield: whole numbers; the end of a range must not be below its start
    @reactive.effect
    def _keep_yield_valid():
        low, high = input.yield_low(), input.yield_high()
        new_low, new_high = yield_values()
        if new_low is not None and new_low != low:
            ui.update_numeric("yield_low", value=new_low)
        if new_high is not None and new_high != high:
            ui.update_numeric("yield_high", value=new_high)

    @render.ui
    def yield_hint():
        low, high = yield_values()
        if None not in (low, high) and high < low:
            return ui.p("The top of the range must be at least the bottom.", class_="text-danger small")

    @reactive.effect
    @reactive.event(input.build)
    async def _build():
        doc_bytes.set(None)
        pr_result.set(None)

        title = input.title().strip()
        if not title:
            ui.notification_show("Please enter a title.", type="error")
            return

        low, high = yield_values()
        if None not in (low, high) and high < low:
            ui.notification_show("The top of the yield range must be at least the bottom.", type="error")
            return

        photo = None
        try:
            upload, url = input.photo(), input.photo_url().strip()
            if upload:
                photo = Path(upload[0]["datapath"]).read_bytes()
            elif url:
                photo = await fetch_bytes(url)
        except Exception as e:
            ui.notification_show(
                f"Couldn't get the image ({e}). Browsers block downloads from many "
                "sites - try saving the image and uploading it instead.",
                type="error",
                duration=12,
            )
            return

        try:
            built = build_recipe(
                title=title,
                prep=minutes("prep"),
                cook=minutes("cook"),
                total=minutes("total"),
                yield_low=low,
                yield_high=high,
                yield_unit=input.yield_unit(),
                description=input.description(),
                ingredients=input.ingredients(),
                directions=input.directions(),
                photo=photo,
            )
        except Exception as e:
            ui.notification_show(f"Couldn't build the document: {e}", type="error", duration=12)
            return

        doc_bytes.set(built)
        doc_title.set(title)
        doc_name.set(re.sub(r"[^\w-]+", "_", title).strip("_") + ".docx")

        if not peek(show_pr):
            show_pr.set(True)  # the panel renders with the slug already filled in
        else:
            with reactive.isolate():
                current_slug = (input.pr_slug() or "").strip()
            if not current_slug:
                ui.update_text("pr_slug", value=slugify_recipe(title))

        ui.notification_show("Document ready - download it or open a PR.", type="message")

    @render.ui
    def download_area():
        if doc_bytes.get() is None:
            return ui.span("Fill in the recipe, then click Create Word doc.", class_="text-muted")
        return ui.download_button("download_doc", "Download .docx", class_="btn-success")

    @render.download_button(filename=lambda: peek(doc_name), media_type=DOCX_MIME)
    def download_doc():
        yield peek(doc_bytes)

    @render.ui
    def pr_panel():
        if not show_pr.get():
            return None
        return pr_panel_ui(slug=slugify_recipe(peek(doc_title)))

    # Only the button that can be used right now is shown
    @render.ui
    def gh_controls():
        status = gh_state().get("status")
        if status in ("requesting", "waiting"):
            button = ui.input_action_button("btn_gh_cancel", "Cancel Login", class_="btn-outline-warning")
        elif status == "connected":
            button = ui.input_action_button("btn_gh_disconnect", "Disconnect", class_="btn-outline-secondary")
        else:
            button = ui.input_action_button("btn_gh_connect", "Connect GitHub Account")
        return ui.div(button, class_="mb-2")

    @reactive.effect
    def _sync_pr_button():
        can_submit = (
            doc_bytes.get() is not None
            and gh_token() is not None
            and not pr_busy.get()
        )
        ui.update_action_button("btn_open_pr", disabled=not can_submit)

    @render.ui
    def gh_auth_banner():
        s = gh_state()
        status = s.get("status")
        if status == "requesting":
            return ui.div("Requesting a GitHub login code...", class_="text-muted small mb-2")
        if status == "waiting":
            code, uri = s["user_code"], s["verification_uri"]
            return ui.div(
                ui.div("Authorize GitHub in the new tab using this code:", class_="fw-semibold"),
                ui.div(
                    ui.tags.code(code, class_="fs-5 px-2 py-1 bg-white border rounded"),
                    ui.tags.button(
                        "Copy Code",
                        type="button",
                        class_="btn btn-sm btn-outline-primary",
                        **{"data-gh-copy": code},
                    ),
                    class_="d-flex align-items-center gap-2 my-2",
                ),
                ui.div(
                    "No tab opened? ",
                    ui.tags.a(f"Open {uri}", href=uri, target="_blank", rel="noopener noreferrer"),
                    class_="mb-1",
                ),
                ui.div("Waiting for approval. Click Cancel Login to stop.", class_="text-muted"),
                class_="alert alert-info py-2 small",
            )
        if status == "connected":
            return ui.div("GitHub connected for this session.", class_="text-success small mb-2")
        if status == "error":
            return ui.div(s.get("message", "GitHub login failed."), class_="alert alert-danger py-2 small")
        return ui.div(
            "Not connected. Connect GitHub to open a PR from your account.",
            class_="text-muted small mb-2",
        )

    @reactive.effect
    @reactive.event(input.btn_open_pr)
    async def _open_pr():
        if peek(pr_busy):
            return
        raw_doc = doc_bytes.get()
        token = gh_token()
        if raw_doc is None or not token:
            ui.notification_show("Build a .docx and connect GitHub first.", type="error")
            return

        pr_busy.set(True)
        pr_result.set({"info": "Forking (if needed), committing .docx, and opening pull request..."})
        try:
            title = peek(doc_title) or (input.title() or "").strip() or "Recipe"
            slug = (input.pr_slug() or "").strip() or slugify_recipe(title)
            notes = (input.pr_notes() or "").strip()
            res = await submit_recipe_pr(
                token=token,
                title=title,
                docx_bytes=raw_doc,
                slug=slug,
                notes=notes,
            )
            status = res.get("_status", 500)
            if status == 201 and res.get("pr_url"):
                pr_result.set({
                    "ok": True,
                    "pr_url": res["pr_url"],
                    "path": res.get("path", f"recipes/docx/{slug}.docx"),
                })
            elif status == 401:
                pr_result.set({"error": "GitHub rejected the login. Click Disconnect, then connect again."})
            elif status == 429:
                retry = res.get("retry_after_seconds", "some")
                pr_result.set({
                    "error": f"{res.get('error', 'Rate limit exceeded')} (retry in ~{retry}s).",
                })
            else:
                pr_result.set({"error": res.get("error") or f"PR failed (HTTP {status})."})
        except Exception as e:
            pr_result.set({"error": f"Request failed: {e}"})
        finally:
            pr_busy.set(False)

    @render.ui
    def pr_status():
        info = pr_result.get()
        if not info:
            return None
        if info.get("info"):
            return ui.div(info["info"], class_="text-muted small mt-2")
        if info.get("ok"):
            return ui.div(
                "Pull request opened (",
                ui.tags.code(info["path"]),
                "): ",
                ui.tags.a(info["pr_url"], href=info["pr_url"], target="_blank", rel="noopener noreferrer"),
                class_="alert alert-success py-2 small mt-2",
            )
        return ui.div(info.get("error", "Unknown error"), class_="alert alert-danger py-2 small mt-2")