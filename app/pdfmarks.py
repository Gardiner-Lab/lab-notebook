"""
Marking up a PDF: its pages drawn as pictures for the editor to draw on, and
the marks put into a copy of the PDF.

The marks are the photo editor's (static/js/markup.js): pen and highlighter
strokes, lines, arrows, boxes, ellipses and text, each with the page it is on
(pg, from 0). Their points are in PDF points from the page's top-left corner as
it is shown: cropped, and turned as the PDF says. They go into the copy as
drawing, not as a picture, so the PDF's own text stays sharp and can still be
selected and searched, and the marks print as sharply.
"""

import io
import math
from typing import Dict, List

MAX_PAGES = 500
# The long side of a page drawn for the editor, in pixels: sharp on a large screen.
RENDER_PX = 2000


class PdfError(ValueError):
    """The PDF could not be read."""


def _document(data: bytes):
    import pypdfium2 as pdfium
    try:
        return pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise PdfError(f'The PDF could not be read ({exc})') from exc


def pages(data: bytes) -> List[Dict]:
    """Each page's size as it is shown, in points."""
    doc = _document(data)
    try:
        if len(doc) > MAX_PAGES:
            raise PdfError(f'Only PDFs of up to {MAX_PAGES} pages can be marked up')
        return [{'w': round(w, 2), 'h': round(h, 2)} for w, h in (doc[i].get_size() for i in range(len(doc)))]
    finally:
        doc.close()


def render(data: bytes, index: int) -> bytes:
    """A page as a PNG, its long side RENDER_PX pixels (or less, for a small page drawn at 3×)."""
    doc = _document(data)
    try:
        if not 0 <= index < len(doc):
            raise PdfError('No such page')
        page = doc[index]
        w, h = page.get_size()
        scale = min(3.0, RENDER_PX / max(w, h, 1))
        image = page.render(scale=scale).to_pil()
        out = io.BytesIO()
        image.save(out, 'PNG', optimize=False, compress_level=6)
        return out.getvalue()
    finally:
        doc.close()


def _shown_to_pdf(page):
    """The matrix from a page's shown points (top-left corner, y down) to its own (PDF user space)."""
    x0, y0, x1, y1 = (float(v) for v in page.cropbox)
    rotate = int(page.get('/Rotate', 0) or 0) % 360
    return {0: (1, 0, 0, -1, x0, y1),
            90: (0, 1, 1, 0, x0, y0),
            180: (-1, 0, 0, 1, x1, y0),
            270: (0, -1, -1, 0, x1, y1)}.get(rotate, (1, 0, 0, -1, x0, y1))


def _n(v: float) -> str:
    return f'{v:.2f}'.rstrip('0').rstrip('.') or '0'


def _rgb(hex_colour: str) -> str:
    n = int(hex_colour[1:], 16)
    return ' '.join(_n(c / 255) for c in ((n >> 16) & 255, (n >> 8) & 255, n & 255))


def _dark(hex_colour: str) -> bool:
    n = int(hex_colour[1:], 16)
    return ((n >> 16) * 299 + ((n >> 8) & 255) * 587 + (n & 255) * 114) / 1000 < 128


def _text(s: str) -> str:
    """Words for the PDF's own Helvetica: what it cannot write becomes '?'."""
    raw = s.encode('cp1252', 'replace')
    return raw.decode('latin-1').replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')


def _ellipse(cx: float, cy: float, rx: float, ry: float) -> str:
    k = 0.5523
    return (f'{_n(cx + rx)} {_n(cy)} m '
            f'{_n(cx + rx)} {_n(cy + k * ry)} {_n(cx + k * rx)} {_n(cy + ry)} {_n(cx)} {_n(cy + ry)} c '
            f'{_n(cx - k * rx)} {_n(cy + ry)} {_n(cx - rx)} {_n(cy + k * ry)} {_n(cx - rx)} {_n(cy)} c '
            f'{_n(cx - rx)} {_n(cy - k * ry)} {_n(cx - k * rx)} {_n(cy - ry)} {_n(cx)} {_n(cy - ry)} c '
            f'{_n(cx + k * rx)} {_n(cy - ry)} {_n(cx + rx)} {_n(cy - k * ry)} {_n(cx + rx)} {_n(cy)} c')


def drawing(marks: List[Dict], matrix) -> str:
    """The PDF drawing of one page's marks, as markup.js paints them."""
    out = ['q', ' '.join(_n(v) for v in matrix) + ' cm', '1 j']
    for m in marks:
        p, c, w = m['p'], m['c'], m['w']
        out.append('q')
        out.append(f'{_rgb(c)} RG {_rgb(c)} rg {_n(w)} w 1 J')
        if m['t'] in ('pen', 'highlight'):
            if m['t'] == 'highlight':
                out.append('/TTHalf gs 0 J')
            path = [f'{_n(p[0])} {_n(p[1])} m'] + [f'{_n(p[i])} {_n(p[i + 1])} l' for i in range(2, len(p), 2)]
            out.append(' '.join(path) + ' S')
        elif m['t'] in ('line', 'arrow') and len(p) >= 4:
            out.append(f'{_n(p[0])} {_n(p[1])} m {_n(p[2])} {_n(p[3])} l S')
            if m['t'] == 'arrow':
                angle = math.atan2(p[3] - p[1], p[2] - p[0])
                head = max(w * 4, 10)
                ax, ay = p[2] - head * math.cos(angle - 0.45), p[3] - head * math.sin(angle - 0.45)
                bx, by = p[2] - head * math.cos(angle + 0.45), p[3] - head * math.sin(angle + 0.45)
                out.append(f'{_n(p[2])} {_n(p[3])} m {_n(ax)} {_n(ay)} l {_n(bx)} {_n(by)} l h f')
        elif m['t'] == 'rect' and len(p) >= 4:
            out.append(f'{_n(min(p[0], p[2]))} {_n(min(p[1], p[3]))} {_n(abs(p[2] - p[0]))} {_n(abs(p[3] - p[1]))} re S')
        elif m['t'] == 'ellipse' and len(p) >= 4:
            out.append(_ellipse((p[0] + p[2]) / 2, (p[1] + p[3]) / 2,
                                abs(p[2] - p[0]) / 2 or 0.1, abs(p[3] - p[1]) / 2 or 0.1) + ' S')
        elif m['t'] == 'text':
            # As the editor writes it: the line's top at the point, outlined in the opposite shade.
            outline = '1 1 1' if _dark(c) else '0 0 0'
            out.append(f'{outline} RG {_n(max(2, w / 7))} w')
            for i, line in enumerate(str(m.get('s') or '').split('\n')):
                if not line:
                    continue
                y = p[1] + i * w * 1.2 + w * 0.8
                shown = _text(line)
                # The y axis points down here, so the text matrix turns the letters up again.
                for mode in (1, 0):
                    out.append(f'BT /TTFont {_n(w)} Tf {mode} Tr 1 0 0 -1 {_n(p[0])} {_n(y)} Tm ({shown}) Tj ET')
        out.append('Q')
    out.append('Q')
    return '\n'.join(out)


def _mended(data: bytes) -> bytes:
    """The PDF as pdfium reads it, written out again whole."""
    doc = _document(data)
    try:
        out = io.BytesIO()
        doc.save(out)
        return out.getvalue()
    finally:
        doc.close()


def stamp(data: bytes, marks: List[Dict]) -> bytes:
    """A copy of the PDF with the marks drawn into its pages."""
    from pypdf import PageObject, PdfReader, PdfWriter
    from pypdf.errors import PdfReadError
    from pypdf.generic import (DecodedStreamObject, DictionaryObject, FloatObject, NameObject)
    def read(pdf: bytes):
        reader = PdfReader(io.BytesIO(pdf))
        if reader.is_encrypted:
            reader.decrypt('')
        return PdfWriter(clone_from=reader)
    try:
        writer = read(data)
    except (PdfReadError, ValueError, KeyError):
        # A damaged PDF (no table of where its parts are, say) that browsers still show: written out
        # again by pdfium, which mends it, then marked up.
        try:
            writer = read(_mended(data))
        except (PdfReadError, ValueError, KeyError) as exc:
            raise PdfError(f'The PDF could not be read ({exc})') from exc
    by_page: Dict[int, List[Dict]] = {}
    for m in marks:
        by_page.setdefault(int(m.get('pg') or 0), []).append(m)
    for index, page_marks in sorted(by_page.items()):
        if not 0 <= index < len(writer.pages):
            raise PdfError('A mark is on a page the PDF does not have')
        page = writer.pages[index]
        overlay = PageObject.create_blank_page(width=float(page.mediabox.width), height=float(page.mediabox.height))
        stream = DecodedStreamObject()
        stream.set_data(drawing(page_marks, _shown_to_pdf(page)).encode('latin-1'))
        overlay[NameObject('/Contents')] = writer._add_object(stream)
        overlay[NameObject('/Resources')] = DictionaryObject({
            NameObject('/Font'): DictionaryObject({NameObject('/TTFont'): DictionaryObject({
                NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'),
                NameObject('/BaseFont'): NameObject('/Helvetica-Bold'),
                NameObject('/Encoding'): NameObject('/WinAnsiEncoding')})}),
            NameObject('/ExtGState'): DictionaryObject({NameObject('/TTHalf'): DictionaryObject({
                NameObject('/CA'): FloatObject(0.35), NameObject('/ca'): FloatObject(0.35)})}),
        })
        page.merge_page(overlay)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
