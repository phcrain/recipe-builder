import io

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Inches
from PIL import Image, UnidentifiedImageError

import src.builder as b


# Test helpers
def make_image(size=(800, 600), mode='RGB'):
    """Bytes of a plain red PNG to use as a test photo."""
    buf = io.BytesIO()
    Image.new('RGB', size, 'red').convert(mode).save(buf, 'PNG')
    return buf.getvalue()


def build(**kwargs):
    """Build a recipe (default title if none given) and read it back as a Document."""
    kwargs.setdefault('title', 'Test Recipe')
    return Document(io.BytesIO(b.build_recipe(**kwargs)))


def header_lines(doc):
    """Lines of text in the left header cell: the title, then the detail rows."""
    return doc.tables[0].rows[0].cells[0].text.split('\n')


# --------------------------------------------------------------------------
# Text parsing / formatting
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    'n, expected',
    [
        (0, '0 minutes'),
        (1, '1 minute'),
        (45, '45 minutes'),
        (60, '1 hour'),
        (61, '1 hour 1 minute'),
        (120, '2 hours'),
        (145, '2 hours 25 minutes'),
        ('45', '45 minutes'),
        (65.999, '1 hour 5 minutes'),
    ],
)
def test_format_minutes(n, expected):
    assert b.format_minutes(n) == expected


@pytest.mark.parametrize(
    'low, high, unit, expected',
    [
        (4, None, 'servings', '4 servings'),
        (1, None, 'servings', '1 serving'),
        (1, None, 'Servings', '1 serving'),
        (1, 1, 'servings', '1 serving'),
        (4, 4, 'servings', '4 servings'),
        (4, 6, 'servings', '4-6 servings'),
        ('4', 6, 'sandwiches', '4-6 sandwiches'),
        (1.9, None, 'servings', '1 serving'),
        (65, 3, 'servings', '65-3 servings'),
        # Custom units are used as typed
        (1, None, 'loaf', '1 loaf'),
        (1, None, 'loaves', '1 loaves'),
        (4, None, '  cups ', '4 cups'),
        # A blank unit means servings
        (4, None, '', '4 servings'),
        (4, None, None, '4 servings'),
        (1, None, '', '1 serving'),
        # No amount, no yield
        (None, None, 'servings', ''),
        (None, 6, 'servings', ''),
    ],
)
def test_format_yield(low, high, unit, expected):
    assert b.format_yield(low, high, unit) == expected


@pytest.mark.parametrize(
    'text, expected',
    [
        ('a\nb', ['a', 'b']),
        ('  a  \n\n  b\n', ['a', 'b']),
        ('one line', ['one line']),
        ('', []),
        ('\n \n', []),
    ],
)
def test_split_lines(text, expected):
    assert b.split_lines(text) == expected


@pytest.mark.parametrize(
    'text, expected',
    [
        ('one\ntwo\n\nthree', ['one two', 'three']),
        ('one\n  \n\n\ntwo', ['one', 'two']),
        ('  one  ', ['one']),
        ('one\n   two   \n three', ['one two three']),
        ('', []),
        ('\n\n', []),
    ],
)
def test_split_paragraphs(text, expected):
    assert b.split_paragraphs(text) == expected


@pytest.mark.parametrize(
    'text, expected',
    [
        ('2 tablespoons oil', '2 tbsp oil'),
        ('1 Tablespoon oil', '1 tbsp oil'),
        ('1 TEASPOON salt', '1 tsp salt'),
        ('3 teaspoons salt', '3 tsp salt'),
        ('1/2 cups rice', '1/2 c rice'),
        ('1 cup rice', '1 c rice'),
        ('1 cup rice, 2 tablespoons oil', '1 c rice, 2 tbsp oil'),
        ('1 tbsp oil', '1 tbsp oil'),
        ('2 cupcakes', '2 cupcakes'),
        ('1 onion', '1 onion'),
        ('', ''),
    ],
)
def test_abbreviate_units(text, expected):
    assert b.abbreviate_units(text) == expected


@pytest.mark.parametrize(
    'text, expected',
    [
        # Markers
        ('Step 1\nDo A\nStep 2\nDo B', ['Do A', 'Do B']),
        ('Step 1: Do A\nStep 2: Do B', ['Do A', 'Do B']),
        ('Step 1. Do A\nStep 2) Do B', ['Do A', 'Do B']),
        ('step 1 - Do A\nstep 2 - Do B', ['Do A', 'Do B']),
        ('1. Do A\n2) Do B', ['Do A', 'Do B']),
        ('Step 1\n\nDo A\n\nStep 2\n\nDo B', ['Do A', 'Do B']),
        # The numbers themselves are ignored
        ('Step 5\nDo A\nStep 9\nDo B', ['Do A', 'Do B']),
        # Lines after a marker are joined into that step
        ('Step 1\nDo A\nstill A\nStep 2: Do B', ['Do A still A', 'Do B']),
        ('1. Do A\n2) Do B\nmore B', ['Do A', 'Do B more B']),
        # Text before the first marker becomes its own step
        ('Intro\n1. Do A', ['Intro', 'Do A']),
        # No markers: one step per blank-line separated block...
        ('Do A\nstill A\n\nDo B', ['Do A still A', 'Do B']),
        # ...or per line when there are no blank lines
        ('Do A\nDo B\nDo C', ['Do A', 'Do B', 'Do C']),
        ('Do A', ['Do A']),
        # Numbers that aren't markers
        ('3.5 cups flour', ['3.5 cups flour']),
        ('Heat oven\n350 degrees', ['Heat oven', '350 degrees']),
        ('', []),
        ('  \n ', []),
    ],
)
def test_parse_directions(text, expected):
    assert b.parse_directions(text) == expected


# --------------------------------------------------------------------------
# Photos
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    'size, mode',
    [
        ((800, 1600), 'RGB'),  # tall
        ((3000, 500), 'RGB'),  # wide
        ((100, 100), 'RGB'),  # small
        ((600, 400), 'RGBA'),
        ((600, 400), 'P'),
        ((600, 400), 'L'),
    ],
)
def test_prepare_photo_size_and_type(size, mode):
    img = Image.open(b.prepare_photo(make_image(size, mode)))
    assert img.format == 'JPEG'
    assert img.mode == 'RGB'
    assert img.size == (1400, 944)


def test_prepare_photo_flattens_transparency_to_white():
    buf = io.BytesIO()
    Image.new('RGBA', (600, 400), (255, 0, 0, 0)).save(buf, 'PNG')  # fully transparent
    img = Image.open(b.prepare_photo(buf.getvalue()))
    assert all(v >= 250 for v in img.getpixel((10, 10)))


def test_prepare_photo_crops_from_the_center():
    wide = Image.new('RGB', (3000, 500), 'red')
    wide.paste('blue', (1500, 0, 3000, 500))  # right half blue
    buf = io.BytesIO()
    wide.save(buf, 'PNG')

    img = Image.open(b.prepare_photo(buf.getvalue()))
    r, _, b_left = img.getpixel((100, 470))
    r2, _, b_right = img.getpixel((1300, 470))
    assert r > 200 and b_left < 60  # left side still red
    assert r2 < 60 and b_right > 200  # right side still blue


def test_prepare_photo_returns_start_of_buffer():
    assert b.prepare_photo(make_image()).read(2) == b'\xff\xd8'  # JPEG magic number


def test_prepare_photo_rejects_non_images():
    with pytest.raises(UnidentifiedImageError):
        b.prepare_photo(b'definitely not an image')


# --------------------------------------------------------------------------
# build_recipe
# --------------------------------------------------------------------------
@pytest.mark.parametrize('title', ['', '   ', '\n\t'])
def test_build_recipe_requires_title(title):
    with pytest.raises(ValueError):
        b.build_recipe(title)


def test_build_recipe_returns_a_docx():
    data = b.build_recipe('  Soup  ')
    assert isinstance(data, bytes)
    assert data[:2] == b'PK'  # .docx files are zips
    assert Document(io.BytesIO(data)).core_properties.title == 'Soup'


def test_build_recipe_title_in_header_and_footer():
    doc = build(title='  Butternut Squash Soup ')
    assert header_lines(doc)[0] == 'Butternut Squash Soup'
    assert doc.sections[0].footer.paragraphs[0].text.strip() == 'Butternut Squash Soup'


@pytest.mark.parametrize(
    'length, expected_pt',
    [
        (5, 26),
        (24, 26),
        (25, 22),
        (36, 22),
        (37, 20),
    ],
)
def test_build_recipe_title_size_shrinks_with_length(length, expected_pt):
    doc = build(title='a' * length)
    run = doc.tables[0].rows[0].cells[0].paragraphs[0].runs[0]
    assert run.font.size.pt == expected_pt


@pytest.mark.parametrize(
    'kwargs, expected',
    [
        ({}, []),
        # Total defaults to prep + cook
        (
            {'prep': 15, 'cook': 90},
            ['Total Time\t1 hour 45 minutes', 'Prep Time\t15 minutes', 'Cook Time\t1 hour 30 minutes'],
        ),
        ({'cook': 30}, ['Total Time\t30 minutes', 'Cook Time\t30 minutes']),
        # An explicit total wins
        (
            {'prep': 15, 'cook': 90, 'total': 120},
            ['Total Time\t2 hours', 'Prep Time\t15 minutes', 'Cook Time\t1 hour 30 minutes'],
        ),
        ({'total': 45}, ['Total Time\t45 minutes']),
        # Total set to 0 leaves the row out
        ({'prep': 15, 'total': 0}, ['Prep Time\t15 minutes']),
        # Yield: an amount, a range, a custom unit
        ({'yield_low': 4}, ['Yield\t4 servings']),
        ({'yield_low': 4, 'yield_high': 6}, ['Yield\t4-6 servings']),
        ({'yield_low': 2, 'yield_unit': 'loaves'}, ['Yield\t2 loaves']),
        ({'yield_high': 6}, []),  # a range needs its start
        (
            {'prep': 5, 'yield_low': 4},
            ['Total Time\t5 minutes', 'Prep Time\t5 minutes', 'Yield\t4 servings'],
        ),
    ],
)
def test_build_recipe_detail_rows(kwargs, expected):
    assert header_lines(build(**kwargs))[1:] == expected


def test_build_recipe_body_text():
    doc = build(
        description='Para one\nstill one\n\nPara two',
        ingredients='2 tablespoons oil\n\n1 cup stock\n',
        directions='1. Chop\n2. Simmer',
    )
    text = [p.text for p in doc.paragraphs if p.text]  # skip the empty spacer paragraphs
    assert text == [
        'Para one still one',
        'Para two',
        'INGREDIENTS',
        '2 tbsp oil',
        '1 c stock',
        'DIRECTIONS',
        'Step 1',
        'Chop',
        'Step 2',
        'Simmer',
    ]


def test_build_recipe_with_only_a_title():
    text = [p.text for p in build().paragraphs if p.text]
    assert text == ['INGREDIENTS', 'DIRECTIONS']


def test_build_recipe_directions_formatting():
    doc = build(directions='Chop\nSimmer')
    paras = {p.text: p for p in doc.paragraphs if p.text}

    assert paras['DIRECTIONS'].paragraph_format.page_break_before
    for label in ('INGREDIENTS', 'DIRECTIONS', 'Step 1', 'Step 2'):
        assert paras[label].runs[0].bold
        assert paras[label].paragraph_format.keep_with_next
    assert not paras['Chop'].runs[0].bold


def test_build_recipe_sections_and_columns():
    doc = build()
    cols = [s._sectPr.find(qn('w:cols')).get(qn('w:num')) for s in doc.sections]
    assert len(doc.sections) == 3
    assert cols[1:] == ['2', '1']  # ingredients in two columns, directions in one


def test_build_recipe_page_layout():
    section = build().sections[0]
    assert section.page_width == Inches(8.5)
    assert section.page_height == Inches(11)
    assert section.left_margin == section.right_margin == Inches(1)
    assert section.top_margin == section.bottom_margin == Inches(1)


def test_build_recipe_header_table_xml():
    doc = build()
    table_props = doc.tables[0]._tbl.tblPr
    tags = [el.tag for el in table_props]
    assert tags.index(qn('w:tblCellMar')) < tags.index(qn('w:tblLook'))  # schema order

    left_cell = doc.tables[0].rows[0].cells[0]
    right_pad = left_cell._tc.tcPr.find(qn('w:tcMar')).find(qn('w:right'))
    assert right_pad.get(qn('w:w')) == '115'


def test_build_recipe_sets_zoom_percent():
    zoom = build().settings.element.find(qn('w:zoom'))
    assert zoom.get(qn('w:percent')) == '100'


@pytest.mark.parametrize(
    'photo, expected_pictures',
    [
        (None, 0),
        (make_image(), 1),
        (make_image((100, 3000), 'RGBA'), 1),
    ],
)
def test_build_recipe_photo(photo, expected_pictures):
    assert len(build(photo=photo).inline_shapes) == expected_pictures


def test_build_recipe_photo_goes_in_the_right_cell():
    doc = build(photo=make_image())
    left, right = doc.tables[0].rows[0].cells
    assert len(left._element.xpath('.//w:drawing')) == 0
    assert len(right._element.xpath('.//w:drawing')) == 1


def test_build_recipe_rejects_bad_photo():
    with pytest.raises(UnidentifiedImageError):
        b.build_recipe('Soup', photo=b'definitely not an image')
