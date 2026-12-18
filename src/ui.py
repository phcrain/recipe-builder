from shiny import ui
from src.helpers import MAX_HOURS, MAX_YIELD


def time_inputs(prefix, label):
    """A labelled pair of whole-number inputs: hours (0-99) and minutes (0-59)."""
    return ui.div(
        ui.tags.label(label, class_="form-label fw-semibold mb-1"),
        ui.layout_columns(
            ui.input_numeric(f"{prefix}_h", "Hours", 0, min=0, max=MAX_HOURS, step=1),
            ui.input_numeric(f"{prefix}_m", "Minutes", 0, min=0, max=59, step=1),
            col_widths=(6, 6),
        ),
    )


details_card = ui.card(
    ui.card_header("Details"),
    ui.input_text("title", "Title", placeholder="e.g. Butternut Squash Soup", width="100%"),
    time_inputs("prep", "Prep time"),
    time_inputs("cook", "Cook time"),
    time_inputs("total", "Total time"),
    ui.div(
        ui.output_text("total_status", inline=True),
        " ",
        ui.input_action_link("reset_total", "Reset to prep + cook"),
        class_="small text-muted mb-3",
    ),
    ui.tags.label("Yield", class_="form-label fw-semibold mb-1"),
    ui.input_switch("yield_range", "Range (e.g. 4-6)", False),
    ui.layout_columns(
        ui.input_numeric("yield_low", "Amount", 4, min=1, max=MAX_YIELD, step=1),
        ui.panel_conditional(
            "input.yield_range",
            ui.input_numeric("yield_high", "Up to", 6, min=1, max=MAX_YIELD, step=1),
        ),
        ui.input_text("yield_unit", "Unit", value="servings"),
        col_widths=(4, 4, 4),
    ),
    ui.output_ui("yield_hint"),
    ui.input_file("photo", "Photo", accept=["image/*"], multiple=False, width="100%"),
    ui.input_text("photo_url", "...or paste an image URL", placeholder="https://...", width="100%"),
    ui.p(
        "An upload wins if both are given. Many sites block downloads from the "
        "browser, so if a URL fails, save the image and upload it instead. "
        "The photo is center-cropped to the recipe photo size.",
        class_="small text-muted",
    ),
    ui.input_text_area(
        "description",
        "Description (blank line between paragraphs)",
        rows=7,
        width="100%",
        resize="vertical",
    ),
)

recipe_card = ui.card(
    ui.card_header("Recipe"),
    ui.input_text_area(
        "ingredients",
        "Ingredients (one per line)",
        rows=12,
        width="100%",
        resize="vertical",
    ),
    ui.input_text_area(
        "directions",
        "Directions (paste as-is; 'Step 1' / '1.' markers are optional)",
        rows=16,
        width="100%",
        resize="vertical",
    ),
)

app_ui = ui.page_fluid(
    ui.h2("Recipe Doc Builder", class_="mt-3"),
    ui.layout_columns(details_card, recipe_card, col_widths=(6, 6)),
    ui.div(
        ui.input_action_button("build", "Create Word doc", class_="btn-primary"),
        ui.output_ui("download_area"),
        class_="d-flex align-items-center gap-3 my-3",
    ),
    ui.div(
        "SHINYLIVE_APP_READY",
        id="app-ready",
        style="display: none;"
    ),
    title="Recipe Doc Builder",
)
