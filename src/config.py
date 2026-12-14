from docx.shared import Emu, Inches, Pt

# Layout constants
BODY_FONT = "Calibri"
BODY_SIZE = Pt(12)
TITLE_FONT = "Californian FB"
FOOTER_SIZE = Pt(10)
PHOTO_W = Emu(3608705)  # ~3.95" wide
PHOTO_H = Emu(2432058)  # ~2.66" tall
LEFT_COL_W = Inches(6.5) - PHOTO_W  # 8.5" page with 1" margins = 6.5" of text
DETAIL_TAB = Inches(1)
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
