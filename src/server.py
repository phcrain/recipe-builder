import asyncio
import re
from pathlib import Path
from shiny import reactive, render, ui
from src.builder import build_recipe
from src.config import DOCX_MIME
from src.github_pr import (
    poll_device_token,
    request_device_code,
    slugify_recipe,
    submit_recipe_pr,
    copy_to_clipboard,
)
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

    gh_token = reactive.Value(None)
    device_prompt = reactive.Value(None)  # {"verification_uri": ..., "user_code": ...}
    pr_result = reactive.Value(None)
    pr_busy = reactive.Value(False)
    gh_polling = reactive.Value(False)
    auth_gen = reactive.Value(0)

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

    # Enable PR button only when both a docx and a GitHub session exist
    @reactive.effect
    def _sync_pr_button():
        polling = gh_polling.get()
        can_submit = (
                (doc_bytes.get() is not None)
                and (gh_token.get() is not None)
                and (not pr_busy.get())
        )
        ui.update_action_button("btn_open_pr", disabled=not can_submit)
        ui.update_action_button("btn_gh_connect", disabled=polling)
        ui.update_action_button("btn_gh_cancel", disabled=not polling)

    @reactive.effect
    @reactive.event(input.btn_gh_cancel)
    def _cancel_gh_login():
        auth_gen.set(peek(auth_gen) + 1)
        gh_polling.set(False)
        device_prompt.set(None)
        ui.notification_show("Cancelled GitHub login.", type="message")

    @reactive.effect
    @reactive.event(input.btn_gh_disconnect)
    def _disconnect_gh():
        auth_gen.set(peek(auth_gen) + 1)
        gh_polling.set(False)
        gh_token.set(None)
        device_prompt.set(None)
        pr_result.set(None)
        ui.notification_show("Disconnected GitHub session.", type="message")

    @reactive.effect
    @reactive.event(input.btn_copy_code)
    def _copy_device_code():
        prompt = peek(device_prompt) or {}
        code = prompt.get("user_code")
        if not code:
            return
        copy_to_clipboard(code)
        device_prompt.set({**prompt, "copied": True})
        ui.notification_show("Copied code to clipboard.", type="message")

    @reactive.effect
    @reactive.event(input.btn_gh_connect)
    async def _connect_gh():
        if peek(gh_polling):
            return

        gen = peek(auth_gen) + 1
        auth_gen.set(gen)
        gh_polling.set(True)
        device_prompt.set({"info": "Requesting GitHub device code..."})

        try:
            try:
                flow = await request_device_code()
            except Exception as e:
                device_prompt.set({"error": f"Failed to start GitHub login: {e}"})
                return

            if gen != peek(auth_gen):
                return

            status = flow.get("_status", 200)
            device_code = flow.get("device_code")
            user_code = flow.get("user_code")
            verification_uri = flow.get("verification_uri")
            interval = max(int(flow.get("interval", 5) or 5), 5)
            expires_in = int(flow.get("expires_in", 600) or 600)

            if status >= 400 or not device_code or not user_code or not verification_uri:
                msg = flow.get("error_description") or flow.get("error") or f"Device flow failed (HTTP {status})."
                device_prompt.set({"error": msg})
                return

            device_prompt.set({
                "verification_uri": verification_uri,
                "user_code": user_code,
                "copied": False,
            })
            copy_to_clipboard(user_code)
            try:
                import js

                js.window.open(verification_uri, "_blank", "noopener,noreferrer")
            except Exception:
                pass
            ui.notification_show(
                f"Code {user_code} copied — authorize in the new tab.",
                type="message",
                duration=15,
            )

            elapsed = 0
            while elapsed < expires_in and gen == peek(auth_gen):
                await asyncio.sleep(interval)
                elapsed += interval
                if gen != peek(auth_gen):
                    return

                try:
                    token_resp = await poll_device_token(device_code)
                except Exception as e:
                    device_prompt.set({"error": f"Polling error: {e}"})
                    return

                if gen != peek(auth_gen):
                    return

                poll_status = token_resp.get("_status", 200)
                if poll_status == 429:
                    device_prompt.set({"error": "Rate limited (429) while polling GitHub. Wait a minute and retry."})
                    return

                if "access_token" in token_resp:
                    gh_token.set(token_resp["access_token"])
                    device_prompt.set(None)
                    ui.notification_show("GitHub account connected.", type="message")
                    return

                err = token_resp.get("error")
                if err == "authorization_pending":
                    continue
                if err == "slow_down":
                    interval = min(interval + 10, 30)
                    continue

                device_prompt.set({
                    "error": token_resp.get("error_description") or f"Auth failed: {err or poll_status}",
                })
                return

            if gen == peek(auth_gen):
                device_prompt.set({"error": "Device code expired. Click Connect GitHub Account to try again."})
        finally:
            if gen == peek(auth_gen):
                gh_polling.set(False)

    @render.ui
    def gh_auth_banner():
        prompt = device_prompt.get()
        if prompt:
            if "error" in prompt:
                return ui.div(prompt["error"], class_="alert alert-danger py-2 small")
            if "info" in prompt:
                return ui.div(prompt["info"], class_="text-muted small mb-2")
            return ui.div(
                ui.div("Authorize GitHub in the new tab using this code:", class_="fw-semibold"),
                ui.div(
                    ui.tags.code(prompt["user_code"], class_="fs-5 px-2 py-1 bg-white border rounded"),
                    ui.input_action_button(
                        "btn_copy_code",
                        "Copied!" if prompt.get("copied") else "Copy Code",
                        class_="btn-sm btn-outline-primary",
                    ),
                    class_="d-flex align-items-center gap-2 my-2",
                ),
                ui.div(
                    ui.tags.a(
                        f"Open {prompt['verification_uri']}",
                        href=prompt["verification_uri"],
                        target="_blank",
                        rel="noopener noreferrer",
                    ),
                    class_="mb-1",
                ),
                ui.div(
                    "Polling GitHub until approved—click Cancel Login above to abort.",
                    class_="text-muted",
                ),
                class_="alert alert-info py-2 small",
            )
        if gh_token.get():
            return ui.div("GitHub connected for this session.", class_="text-success small mb-2")
        return ui.div("Not connected. Connect GitHub to open a PR from your account.", class_="text-muted small mb-2")

    @reactive.effect
    @reactive.event(input.btn_open_pr)
    async def _open_pr():
        raw_doc = doc_bytes.get()
        token = gh_token.get()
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