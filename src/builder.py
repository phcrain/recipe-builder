import io
import re
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from PIL import Image, ImageOps
from src.config import (
    BODY_FONT,
    BODY_SIZE,
    TITLE_FONT,
    FOOTER_SIZE,
    PHOTO_W,
    PHOTO_H,
    LEFT_COL_W,
    DETAIL_TAB
)

STEP_MARKER = re.compile(r"^(?:step\s*\d+\s*[:.)-]?|\d+\s*[.)](?=\s|$))\s*", re.I)


# --------------------------------------------------------------------------
# Text parsing / formatting
# --------------------------------------------------------------------------
def format_minutes(n):
    """90 -> '1 hour 30 minutes'"""
    hours, mins = divmod(int(n), 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if mins or not hours:
        parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    return " ".join(parts)


def format_yield(low, high=None, unit="servings"):
    """
    (4, None, 'servings') -> '4 servings'     (1, None, 'servings') -> '1 serving'
    (4, 6, 'servings')    -> '4-6 servings'   (4, None, 'cups')     -> '4 cups'
    Custom units are used as typed; only 'servings' gets singularized.
    """
    if low is None:
        return ""
    low = int(low)
    unit = (unit or "").strip() or "servings"
    if high is not None and int(high) != low:
        amount = f"{low}-{int(high)}"
    else:
        amount = str(low)
        if low == 1 and unit.lower() == "servings":
            unit = "serving"
    return f"{amount} {unit}"


def split_lines(text):
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def split_paragraphs(text):
    """Split on blank lines; lines inside a block are joined with spaces."""
    blocks = re.split(r"\n\s*\n", text.strip())
    return [" ".join(b.split()) for b in blocks if b.strip()]


def abbreviate_units(text):
    """tablespoon(s) -> tbsp, teaspoon(s) -> tsp, cup(s) -> c"""
    short = {"tablespoon": "tbsp", "teaspoon": "tsp", "cup": "c"}
    return re.sub(
        r"\b(tablespoon|teaspoon|cup)s?\b",
        lambda m: short[m.group(1).lower()],
        text,
        flags=re.I,
    )


def parse_directions(text):
    """
    Pasted directions -> a list of step strings.

    If there are "Step N" / "N." markers, each marker starts a new step (the
    numbers are ignored and re-numbered later). Otherwise each blank-line
    separated block is a step, or each line if there are no blank lines.
    """
    if any(STEP_MARKER.match(ln) for ln in split_lines(text)):
        steps = []
        for ln in split_lines(text):
            marker = STEP_MARKER.match(ln)
            if marker or not steps:
                steps.append(ln[marker.end():] if marker else ln)
            else:
                steps[-1] += " " + ln  # continuation of the previous step
        return [s.strip() for s in steps if s.strip()]

    steps = split_paragraphs(text)
    return steps if len(steps) > 1 else split_lines(text)


# --------------------------------------------------------------------------
# python-docx helpers (python-docx has no API for these, so edit the xml)
# --------------------------------------------------------------------------
def set_columns(section, num):
    cols = section._sectPr.find(qn("w:cols"))
    cols.set(qn("w:num"), str(num))
    cols.set(qn("w:space"), "720")


def set_margins(props, tag, **sides):
    """Add cell margins (in twips) to a table's <w:tblPr> or a cell's <w:tcPr>."""
    mar = OxmlElement(tag)
    for side, twips in sides.items():
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(twips))
        el.set(qn("w:type"), "dxa")
        mar.append(el)

    # In a table, tblCellMar has to come before tblLook
    look = props.find(qn("w:tblLook"))
    if look is not None:
        look.addprevious(mar)
    else:
        props.append(mar)


def prepare_photo(data):
    """Center-crop image bytes to the recipe photo size and return a JPEG BytesIO."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")

    # Flatten any transparency onto white
    img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")

    width = 1400
    img = ImageOps.fit(img, (width, round(width * PHOTO_H / PHOTO_W)), Image.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    buf.seek(0)
    return buf


# --------------------------------------------------------------------------
# The document builder
# --------------------------------------------------------------------------
def build_recipe(
    title,
    prep=0,
    cook=0,
    total=None,
    yield_low=None,
    yield_high=None,
    yield_unit="servings",
    description="",
    ingredients="",
    directions="",
    photo=None,
):
    """
    Build the recipe doc and return it as .docx bytes.

    Times are whole minutes (0 leaves that row out; total defaults to prep + cook
    if it's None). Yield is a number or a range (low-high) plus a unit.
    `photo` is image bytes or None.
    """
    title = title.strip()
    if not title:
        raise ValueError("A title is required.")
    if total is None:
        total = prep + cook

    doc = Document()
    doc.core_properties.title = title
    doc.core_properties.author = ""

    # python-docx's template leaves out a required attribute on zoom, which
    # strict validators (and some versions of Word) complain about
    zoom = doc.settings.element.find(qn("w:zoom"))
    if zoom is not None:
        zoom.set(qn("w:percent"), "100")

    # Base style: Calibri 12, 8pt after, 1.158 line spacing
    normal = doc.styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = BODY_SIZE
    normal.paragraph_format.space_after = Pt(8)
    normal.paragraph_format.line_spacing = 1.158

    # Page: US Letter, 1" margins
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.left_margin = section.right_margin = Inches(1)
    section.top_margin = section.bottom_margin = Inches(1)
    section.header_distance = section.footer_distance = Inches(0.5)

    # Footer: recipe title, right-aligned, 10pt
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer.add_run(title + "\n").font.size = FOOTER_SIZE

    # Header block: [title + details] | [photo]
    table = doc.add_table(rows=1, cols=2)
    table.autofit = False
    set_margins(table._tbl.tblPr, "w:tblCellMar", top=0, left=0, bottom=0, right=0)
    left, right = table.rows[0].cells
    left.width, right.width = LEFT_COL_W, PHOTO_W
    table.columns[0].width, table.columns[1].width = LEFT_COL_W, PHOTO_W
    set_margins(left._tc.get_or_add_tcPr(), "w:tcMar", right=115)

    # Title shrinks as it gets longer
    n = len(title)
    title_par = left.paragraphs[0]
    title_par.paragraph_format.space_before = Pt(6)
    title_par.paragraph_format.space_after = Pt(30)
    title_run = title_par.add_run(title)
    title_run.font.name = TITLE_FONT
    title_run.font.size = Pt(26 if n <= 24 else 22 if n <= 36 else 20)

    details = {
        "Total Time": format_minutes(total) if total else "",
        "Prep Time": format_minutes(prep) if prep else "",
        "Cook Time": format_minutes(cook) if cook else "",
        "Yield": format_yield(yield_low, yield_high, yield_unit),
    }
    for label, value in details.items():
        if not value:
            continue
        p = left.add_paragraph()
        p.paragraph_format.left_indent = DETAIL_TAB  # hanging indent so
        p.paragraph_format.first_line_indent = -DETAIL_TAB  # wrapped lines line up
        p.paragraph_format.tab_stops.add_tab_stop(DETAIL_TAB, WD_TAB_ALIGNMENT.LEFT)
        p.add_run(label).bold = True
        p.add_run("\t" + value)

    photo_par = right.paragraphs[0]
    photo_par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    photo_par.paragraph_format.space_after = Pt(0)
    if photo:
        photo_par.add_run().add_picture(prepare_photo(photo), width=PHOTO_W, height=PHOTO_H)

    # Description
    doc.add_paragraph()  # breathing room under the header block
    for para in split_paragraphs(description):
        doc.add_paragraph(para)

    # Ingredients: heading, then a continuous 2-column section
    heading = doc.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    heading.paragraph_format.keep_with_next = True
    heading.paragraph_format.space_before = Pt(16)
    heading.add_run("INGREDIENTS").bold = True

    set_columns(doc.add_section(WD_SECTION.CONTINUOUS), 2)
    for line in split_lines(ingredients):
        doc.add_paragraph(abbreviate_units(line))

    # Directions: back to one column, starting on a new page
    set_columns(doc.add_section(WD_SECTION.CONTINUOUS), 1)

    heading = doc.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    heading.paragraph_format.page_break_before = True
    heading.paragraph_format.keep_with_next = True
    heading.add_run("DIRECTIONS").bold = True

    for i, step in enumerate(parse_directions(directions), start=1):
        label = doc.add_paragraph()
        label.paragraph_format.keep_with_next = True
        label.add_run(f"Step {i}").bold = True
        doc.add_paragraph(step)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
