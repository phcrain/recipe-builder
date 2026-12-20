from shiny import ui
from src.gh_auth_js import GH_AUTH_JS
from src.helpers import MAX_HOURS, MAX_YIELD


def pr_panel_ui():
    return ui.card(
        ui.card_header("Publish to phcrain/recipe-library"),
        ui.input_text(
            "pr_slug",
            "File name (<file-name>.docx)",
            placeholder="generated from title if blank",
            width="100%",
        ),
        ui.input_text_area("pr_notes", "PR notes (optional)", rows=2, width="100%"),
        ui.div(
            ui.input_action_button("btn_gh_connect", "Connect GitHub Account"),
            ui.input_action_button(
                "btn_gh_cancel",
                "Cancel Login",
                class_="btn-outline-warning",
                disabled=True,
            ),
            ui.input_action_button(
                "btn_gh_disconnect",
                "Disconnect",
                class_="btn-outline-secondary",
                disabled=True,
            ),
            class_="d-flex flex-wrap gap-2 mb-2",
        ),
        ui.output_ui("gh_auth_banner"),
        ui.input_action_button(
            "btn_open_pr",
            "Create Pull Request",
            class_="btn-outline-primary",
            disabled=True,
        ),
        ui.output_ui("pr_status"),
        class_="mb-4",
    )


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
    ui.head_content(ui.tags.script(ui.HTML(GH_AUTH_JS))),
    ui.div(
        ui.h2("Recipe Doc Builder", class_="mb-0"),
        ui.tags.a(
            ui.tags.svg(
                ui.HTML("""
                    <svg xmlns="http://www.w3.org/2000/svg"
                         width="26"
                         height="26"
                         viewBox="0 0 24 24"
                         fill="currentColor"
                         aria-hidden="true">
                        <path d="M12 .5C5.65 .5.5 5.65.5 12c0 5.1
                        3.3 9.4 7.9 10.9.6.1.8-.3.8-.6v-2.1
                        c-3.2.7-3.9-1.4-3.9-1.4-.5-1.3-1.3-1.6-1.3-1.6
                        -1-.7.1-.7.1-.7 1.1.1 1.7 1.1 1.7 1.1
                        1 .1.7 2.2 3.8 1.6.1-.7.4-1.2.7-1.5
                        -2.6-.3-5.4-1.3-5.4-5.8 0-1.3.5-2.3
                        1.2-3.1-.1-.3-.5-1.5.1-3.1 0 0
                        1-.3 3.2 1.2a11 11 0 0 1 5.8 0
                        c2.2-1.5 3.2-1.2 3.2-1.2.6 1.6.2
                        2.8.1 3.1.8.8 1.2 1.8 1.2 3.1
                        0 4.5-2.8 5.5-5.4 5.8.4.3.8 1
                        .8 2v3c0 .3.2.7.8.6A11.5 11.5
                        0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5Z"/>
                    </svg>
                """),
                viewBox="0 0 24 24",
                width="24",
                height="24",
                fill="currentColor",
                **{"aria-hidden": "true"},
            ),
            href="https://github.com/phcrain/recipe-builder",
            target="_blank",
            rel="noopener noreferrer",
            class_="text-secondary",
            title="View GitHub repository",
            **{"aria-label": "View GitHub repository"},
        ),
        class_="d-flex justify-content-between align-items-center mt-3",
    ),
    ui.layout_columns(details_card, recipe_card, col_widths=(6, 6)),
    ui.div(
        ui.input_action_button("build", "Create Word doc", class_="btn-primary"),
        ui.output_ui("download_area"),
        class_="d-flex align-items-center gap-3 my-3",
    ),
    pr_panel_ui(),
    ui.div(
        "SHINYLIVE_APP_READY",
        id="app-ready",
        style="display: none;",
    ),
    title="Recipe Doc Builder",
)