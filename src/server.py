import re
from pathlib import Path
from shiny import reactive, render, ui
from src.builder import build_recipe
from src.config import DOCX_MIME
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
        import asyncio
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
        # Runs only when Total's own inputs change (prep/cook are read isolated),
        # so our own programmatic updates to Total never look like a user edit
        total = minutes("total")
        with reactive.isolate():
            auto = auto_total()
        custom_total.set(total != auto)

    @reactive.effect
    def _follow_prep_and_cook():
        auto = auto_total()  # re-runs whenever prep or cook change
        with reactive.isolate():
            if custom_total.get():
                # If prep + cook now happens to match the user's own total, go
                # back to following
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

        title = input.title().strip()
        if not title:
            ui.notification_show("Please enter a title.", type="error")
            return

        low, high = yield_values()
        if None not in (low, high) and high < low:
            ui.notification_show("The top of the yield range must be at least the bottom.", type="error")
            return

        # Get the photo: an upload wins over a url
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
            doc_bytes.set(
                build_recipe(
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
            )
        except Exception as e:  # e.g. a file that isn't actually an image
            ui.notification_show(f"Couldn't build the document: {e}", type="error", duration=12)
            return

        # File name: the title with anything that isn't a letter/number/dash made into _
        doc_name.set(re.sub(r"[^\w-]+", "_", title).strip("_") + ".docx")
        ui.notification_show("Document ready - use the Download button.", type="message")

    @render.ui
    def download_area():
        if doc_bytes.get() is None:
            return ui.span("Fill in the recipe, then click Create Word doc.", class_="text-muted")
        return ui.download_button("download_doc", "Download .docx", class_="btn-success")

    @render.download_button(filename=lambda: peek(doc_name), media_type=DOCX_MIME)
    def download_doc():
        yield peek(doc_bytes)
