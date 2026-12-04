"""Naklejki z kodami QR (PDF A4) i pojedyncze kody QR (SVG)."""
import io
from pathlib import Path

import qrcode
import qrcode.image.svg
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

# arkusze etykiet: kolumny, wiersze, szer., wys., margines lewy, górny, odstęp poziomy, pionowy (mm)
PRESETS = {
    "3x8": dict(name="3 × 8 (70 × 37 mm)", cols=3, rows=8, w=70, h=37, left=0, top=0.5, gx=0, gy=0),
    "3x7": dict(name="3 × 7 (63,5 × 38,1 mm, np. L7160)", cols=3, rows=7, w=63.5, h=38.1, left=7.2, top=15.1, gx=2.5, gy=0),
    "2x7": dict(name="2 × 7 (99,1 × 38,1 mm, np. L7163)", cols=2, rows=7, w=99.1, h=38.1, left=4.7, top=15.1, gx=2.5, gy=0),
    "2x4": dict(name="2 × 4 (105 × 74 mm, duże)", cols=2, rows=4, w=105, h=74, left=0, top=0.5, gx=0, gy=0),
}

_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
]
_fonts = None


def _get_fonts():
    """Czcionka z polskimi znakami (Helvetica z reportlab nie ma 'ł', 'ś' itd.)."""
    global _fonts
    if _fonts is None:
        _fonts = ("Helvetica", "Helvetica-Bold")
        local = Path(__file__).parent / "static" / "fonts"
        candidates = [(str(local / "label.ttf"), str(local / "label-bold.ttf"))] + _FONT_CANDIDATES
        for reg, bold in candidates:
            if Path(reg).exists() and Path(bold).exists():
                pdfmetrics.registerFont(TTFont("LabelFont", reg))
                pdfmetrics.registerFont(TTFont("LabelFont-Bold", bold))
                _fonts = ("LabelFont", "LabelFont-Bold")
                break
    return _fonts


def machine_url(base_url, m):
    return f"{base_url}/m/{m['token']}"


def qr_svg(data):
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    return img.to_string(encoding="unicode")


def _fit(c, text, font, size, max_w, min_size=5):
    while size > min_size and c.stringWidth(text, font, size) > max_w:
        size -= 0.5
    while c.stringWidth(text, font, size) > max_w and len(text) > 3:
        text = text[:-2] + "…"
    return text, size


def labels_pdf(machines, base_url, preset="3x8", border=True, footer=""):
    p = PRESETS.get(preset, PRESETS["3x8"])
    reg, bold = _get_fonts()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle("Naklejki QR")
    page_w, page_h = A4
    per_page = p["cols"] * p["rows"]
    W, H = p["w"] * mm, p["h"] * mm
    pad = 2.5 * mm

    for i, m in enumerate(machines):
        if i and i % per_page == 0:
            c.showPage()
        k = i % per_page
        col, row = k % p["cols"], k // p["cols"]
        x = (p["left"] + col * (p["w"] + p["gx"])) * mm
        y = page_h - (p["top"] + (row + 1) * p["h"] + row * p["gy"]) * mm

        if border:
            c.setStrokeColorRGB(0.75, 0.75, 0.75)
            c.setLineWidth(0.3)
            c.rect(x, y, W, H)

        qs = min(H - 2 * pad, W * 0.45)
        w = QrCodeWidget(machine_url(base_url, m), barLevel="M", barBorder=1)
        b = w.getBounds()
        d = Drawing(qs, qs, transform=[qs / (b[2] - b[0]), 0, 0, qs / (b[3] - b[1]), 0, 0])
        d.add(w)
        renderPDF.draw(d, c, x + pad, y + (H - qs) / 2)

        tx = x + pad + qs + 2 * mm
        tw = x + W - pad - tx
        scale = H / (37 * mm)
        lines = []
        title = m["internal_no"] or m["serial"]
        lines.append((title, bold, 13 * scale))
        model = " ".join(filter(None, [m["manufacturer"] if m["manufacturer"] and len(m["manufacturer"]) < 12 else None, m["model"]]))
        if model:
            lines.append((model, reg, 8 * scale))
        lines.append(("SN: " + m["serial"], reg, 7.5 * scale))
        lines.append(("", reg, 3 * scale))
        lines.append(("Usterka? Zeskanuj kod", bold, 7.5 * scale))
        if footer:
            lines.append((footer, reg, 6.5 * scale))

        fitted = [(_fit(c, t, f, s, tw) if t else (t, s)) + (f,) for t, f, s in lines]
        total = sum(s * 1.18 for _, s, _ in fitted)
        cy = y + (H + total) / 2
        c.setFillColorRGB(0, 0, 0)
        for t, s, f in fitted:
            cy -= s * 1.18
            if t:
                c.setFont(f, s)
                c.drawString(tx, cy + s * 0.2, t)
    if not machines:
        c.setFont(reg, 12)
        c.drawString(20 * mm, page_h - 30 * mm, "Brak maszyn do wydruku.")
    c.save()
    return buf.getvalue()
