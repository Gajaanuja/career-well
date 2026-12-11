"""PDF copies of tailored CVs and cover letters.

Word (Windows) or LibreOffice, when installed, give an exact copy. Otherwise the .docx is laid out as a web page
with its own fonts, sizes, colours, spacing, indents, bullets and borders (read from the document and its
styles), and printed to PDF with the Chromium browser that auto-fill already uses.
"""
import html
import os
import re
import subprocess
import sys

from docx import Document
from docx.oxml.ns import qn
from docx.text.hyperlink import Hyperlink

LAST_PDF_METHOD = None

# A font's own "single" line height, as a multiple of its size (Word's 1.0 line spacing for that font).
FONT_LINE_HEIGHT = {"calibri": 1.22, "calibri light": 1.22, "cambria": 1.172, "arial": 1.149, "helvetica": 1.15,
                    "times new roman": 1.15, "georgia": 1.136, "garamond": 1.12, "verdana": 1.215}
# Fonts with the same widths, for computers that don't have the original.
FONT_FALLBACKS = {"calibri": "Carlito", "cambria": "Caladea", "arial": "Liberation Sans",
                  "times new roman": "Liberation Serif"}


def pdf_path_for(docx_path: str) -> str:
    return os.path.splitext(docx_path or "")[0] + ".pdf"


def docx_to_pdf(docx_path: str) -> str | None:
    """Saves a PDF copy next to the .docx. Returns its path, or None if no method worked (never raises)."""
    global LAST_PDF_METHOD
    pdf = pdf_path_for(docx_path)
    if os.path.exists(pdf):
        os.remove(pdf)
    for method, fn in (("LibreOffice", _pdf_libreoffice), ("Word", _pdf_word_windows), ("built-in", _pdf_chromium)):
        try:
            if fn(os.path.abspath(docx_path), os.path.abspath(pdf)) and os.path.exists(pdf):
                LAST_PDF_METHOD = method
                return pdf
        except Exception as e:
            print(f"  [PDF] {method} failed: {str(e)[:150]}")
    print(f"  [PDF] Could not make a PDF of {docx_path}.")
    return None


def _pdf_libreoffice(docx: str, pdf: str) -> bool:
    import shutil
    soffice = shutil.which("soffice") or next((p for p in (
        "/Applications/LibreOffice.app/Contents/MacOS/soffice", r"C:\Program Files\LibreOffice\program\soffice.exe")
        if os.path.exists(p)), None)
    if not soffice:
        return False
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", os.path.dirname(pdf), docx],
                   capture_output=True, timeout=120)
    return os.path.exists(pdf)


def _pdf_word_windows(docx: str, pdf: str) -> bool:
    if sys.platform != "win32":
        return False
    q = lambda s: "'" + s.replace("'", "''") + "'"
    script = (f"$w = New-Object -ComObject Word.Application; $w.Visible = $false; "
              f"$d = $w.Documents.Open({q(docx)}, $false, $true); $d.SaveAs([ref] {q(pdf)}, [ref] 17); "
              f"$d.Close($false); $w.Quit()")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, timeout=120)
    return os.path.exists(pdf)


def _pdf_chromium(docx: str, pdf: str) -> bool:
    from playwright.sync_api import sync_playwright
    doc = Document(docx)
    s = doc.sections[0]
    cm = lambda v, d: f"{(v.cm if v is not None else d):.3f}cm"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.set_content(docx_to_html(doc), wait_until="load")
            # Without the document's own font (e.g. Calibri on a Mac without Office) a wider stand-in is used:
            # shrink the text to the same width so the PDF keeps the line and page breaks you see in Word.
            page.evaluate("""() => {
                const c = document.createElement('canvas').getContext('2d'), s = 'The quick brown fox 0123456789';
                const missing = f => { c.font = `40px "${f}", monospace`; const a = c.measureText(s).width;
                                       c.font = '40px monospace'; return Math.abs(a - c.measureText(s).width) < 0.5; };
                const WIDER = {calibri: 0.91, cambria: 0.95};
                for (const el of document.querySelectorAll('[data-font]')) {
                    const f = el.dataset.font, k = WIDER[f.toLowerCase()];
                    if (k && missing(f) && missing(el.dataset.fallback || f)) {
                        el.style.fontSize = (parseFloat(getComputedStyle(el).fontSize) * k) + 'px';
                    }
                }
            }""")
            page.pdf(path=pdf, width=cm(s.page_width, 21.0), height=cm(s.page_height, 29.7), print_background=True,
                     margin={"top": cm(s.top_margin, 2.54), "bottom": cm(s.bottom_margin, 2.54),
                             "left": cm(s.left_margin, 2.54), "right": cm(s.right_margin, 2.54)})
        finally:
            browser.close()
    return os.path.exists(pdf)


# --- Reading the formatting Word would use (paragraph -> style -> base styles -> document defaults) --------
class _Formats:
    def __init__(self, doc):
        self.doc = doc
        styles = doc.styles.element
        defaults = styles.find(qn("w:docDefaults"))
        self.default_ppr = defaults.find(qn("w:pPrDefault") + "/" + qn("w:pPr")) if defaults is not None else None
        self.default_rpr = defaults.find(qn("w:rPrDefault") + "/" + qn("w:rPr")) if defaults is not None else None
        self.theme = {"major": "Calibri Light", "minor": "Calibri"}
        for rel in doc.part.rels.values():
            if rel.reltype.endswith("/theme"):
                xml = rel.target_part.blob.decode("utf-8", "ignore")
                for kind in ("major", "minor"):
                    m = re.search(rf"<a:{kind}Font>\s*<a:latin typeface=\"([^\"]*)\"", xml)
                    if m and m.group(1):
                        self.theme[kind] = m.group(1)
        self.numbering = {}
        try:
            self.numbering_el = doc.part.numbering_part.element
        except Exception:
            self.numbering_el = None

    # chain of pPr / rPr elements, most specific first
    def _ppr_chain(self, p):
        out = [p._p.pPr] if p._p.pPr is not None else []
        style = p.style
        while style is not None:
            ppr = style.element.find(qn("w:pPr"))
            if ppr is not None:
                out.append(ppr)
            style = style.base_style
        if self.default_ppr is not None:
            out.append(self.default_ppr)
        return out

    def _rpr_chain(self, p, run=None):
        out = []
        if run is not None and run._r.rPr is not None:
            out.append(run._r.rPr)
        style = p.style
        while style is not None:
            rpr = style.element.find(qn("w:rPr"))
            if rpr is not None:
                out.append(rpr)
            style = style.base_style
        if self.default_rpr is not None:
            out.append(self.default_rpr)
        return out

    @staticmethod
    def _first(chain, tag, attr=None):
        for el in chain:
            child = el.find(qn(tag))
            if child is not None and (attr is None or child.get(qn(attr)) is not None):
                return child
        return None

    @staticmethod
    def _on(el) -> bool | None:
        if el is None:
            return None
        return el.get(qn("w:val"), "true") not in ("0", "false", "off")

    # paragraph
    def spacing(self, p) -> dict:
        chain, out = self._ppr_chain(p), {}
        for key in ("before", "after", "line", "lineRule"):
            el = self._first(chain, "w:spacing", f"w:{key}")
            out[key] = el.get(qn(f"w:{key}")) if el is not None else None
        before = int(out["before"]) / 20 if out["before"] else 0.0
        after = int(out["after"]) / 20 if out["after"] else 0.0
        rule, line = out["lineRule"] or "auto", out["line"]
        if line is None:
            line_css = ("multiple", 1.0)
        elif rule == "auto":
            line_css = ("multiple", int(line) / 240)
        else:  # exact / atLeast, in twentieths of a point
            line_css = ("exact" if rule == "exact" else "atLeast", int(line) / 20)
        return {"before": before, "after": after, "line": line_css,
                "contextual": self._on(self._first(chain, "w:contextualSpacing")) or False}

    def indent(self, p, numbering: dict | None) -> tuple[float, float]:
        """(left, first line) in points; a hanging indent is a negative first line. Word's order: the paragraph's
        own indent, then its list's, then its style's."""
        direct = p._p.pPr.find(qn("w:ind")) if p._p.pPr is not None else None
        ind = direct if direct is not None else (numbering or {}).get("ind")
        if ind is None:
            ind = self._first(self._ppr_chain(p)[1 if direct is None and p._p.pPr is not None else 0:], "w:ind")
        if ind is None:
            return 0.0, 0.0
        get = lambda *names: next((int(ind.get(qn(n))) / 20 for n in names if ind.get(qn(n)) is not None), 0.0)
        left = get("w:left", "w:start")
        first = -get("w:hanging") if ind.get(qn("w:hanging")) is not None else get("w:firstLine")
        return left, first

    def alignment(self, p) -> str | None:
        jc = self._first(self._ppr_chain(p), "w:jc")
        val = jc.get(qn("w:val")) if jc is not None else None
        return {"center": "center", "right": "right", "end": "right", "both": "justify", "distribute": "justify"}.get(val)

    def border_bottom(self, p) -> tuple[float, float, str] | None:
        """(line width pt, space pt, colour) of a paragraph's bottom border."""
        pbdr = self._first(self._ppr_chain(p), "w:pBdr")
        b = pbdr.find(qn("w:bottom")) if pbdr is not None else None
        if b is None or b.get(qn("w:val")) in (None, "nil", "none"):
            return None
        color = b.get(qn("w:color"))
        return (int(b.get(qn("w:sz"), "4")) / 8, float(b.get(qn("w:space"), "1")),
                "#" + color if color and color != "auto" else "#000")

    def numbering_info(self, p) -> dict | None:
        """Bullet/number text and indents of a list paragraph (from numbering.xml)."""
        num_pr = self._first(self._ppr_chain(p), "w:numPr")
        if num_pr is None or self.numbering_el is None:
            return None
        num_id_el, ilvl_el = num_pr.find(qn("w:numId")), num_pr.find(qn("w:ilvl"))
        if num_id_el is None or num_id_el.get(qn("w:val")) in (None, "0"):
            return None
        num_id, ilvl = num_id_el.get(qn("w:val")), (ilvl_el.get(qn("w:val")) if ilvl_el is not None else "0")
        key = (num_id, ilvl)
        if key in self.numbering:
            return self.numbering[key]
        info = None
        for num in self.numbering_el.findall(qn("w:num")):
            if num.get(qn("w:numId")) != num_id:
                continue
            abstract_id = num.find(qn("w:abstractNumId")).get(qn("w:val"))
            for ab in self.numbering_el.findall(qn("w:abstractNum")):
                if ab.get(qn("w:abstractNumId")) != abstract_id:
                    continue
                for lvl in ab.findall(qn("w:lvl")):
                    if lvl.get(qn("w:ilvl")) != ilvl:
                        continue
                    fmt = lvl.find(qn("w:numFmt"))
                    text = lvl.find(qn("w:lvlText"))
                    ppr = lvl.find(qn("w:pPr"))
                    info = {"format": fmt.get(qn("w:val")) if fmt is not None else "bullet",
                            "text": text.get(qn("w:val")) if text is not None else "•",
                            "ind": ppr.find(qn("w:ind")) if ppr is not None else None}
        self.numbering[key] = info
        return info

    # run
    def font(self, p, run=None) -> str:
        for el in self._rpr_chain(p, run):
            rf = el.find(qn("w:rFonts"))
            if rf is None:
                continue
            if rf.get(qn("w:ascii")):
                return rf.get(qn("w:ascii"))
            theme = rf.get(qn("w:asciiTheme"))
            if theme:
                return self.theme["major" if theme.startswith("major") else "minor"]
        return "Calibri"

    def size(self, p, run=None) -> float:
        el = self._first(self._rpr_chain(p, run), "w:sz", "w:val")
        return int(el.get(qn("w:val"))) / 2 if el is not None else 10.0

    def flag(self, p, run, tag) -> bool:
        return bool(self._on(self._first(self._rpr_chain(p, run), tag)))

    def color(self, p, run=None) -> str | None:
        el = self._first(self._rpr_chain(p, run), "w:color", "w:val")
        val = el.get(qn("w:val")) if el is not None else None
        return f"#{val}" if val and val != "auto" else None

    def letter_spacing(self, p, run=None) -> float:
        el = self._first(self._rpr_chain(p, run), "w:spacing", "w:val")
        return int(el.get(qn("w:val"))) / 20 if el is not None else 0.0


def _font_css(name: str) -> str:
    fallback = FONT_FALLBACKS.get(name.lower())
    stack = [f"'{name}'"] + ([f"'{fallback}'"] if fallback else []) + \
            (["'Times New Roman'", "serif"] if name.lower() in ("cambria", "times new roman", "georgia", "garamond")
             else ["Arial", "sans-serif"])
    return ", ".join(stack)


def docx_to_html(doc) -> str:
    """The document as a printable page that keeps its own formatting."""
    f = _Formats(doc)
    paragraphs = doc.paragraphs
    specs = []
    for p in paragraphs:
        sp = f.spacing(p)
        specs.append({"style": p.style.name if p.style is not None else "", **sp})
    # Word's "don't add space between paragraphs of the same style" (used by bullet lists).
    for prev, cur in zip(specs, specs[1:]):
        if prev["style"] == cur["style"]:
            if prev["contextual"]:
                prev["after"] = 0.0
            if cur["contextual"]:
                cur["before"] = 0.0
    if specs:
        specs[0]["before"] = 0.0  # Word drops the space above the first line of a page

    counters, out = {}, []
    for p, sp in zip(paragraphs, specs):
        font, size = f.font(p), f.size(p)
        bold, italic = f.flag(p, None, "w:b"), f.flag(p, None, "w:i")
        color, spacing = f.color(p), f.letter_spacing(p)
        kind, line = sp["line"]
        natural = FONT_LINE_HEIGHT.get(font.lower(), 1.2)
        line_css = (f"{line * natural:.3f}" if kind == "multiple" else
                    f"{line:.2f}pt" if kind == "exact" else f"max({line:.2f}pt, {natural:.3f}em)")

        numbering = f.numbering_info(p)
        left, first = f.indent(p, numbering)
        css = [f"font-family:{_font_css(font)}", f"font-size:{size:g}pt", f"line-height:{line_css}",
               f"padding-top:{sp['before']:g}pt", f"padding-bottom:{sp['after']:g}pt",
               f"padding-left:{left:g}pt", f"text-indent:{first:g}pt"]
        if bold:
            css.append("font-weight:bold")
        if italic:
            css.append("font-style:italic")
        if color:
            css.append(f"color:{color}")
        if spacing:
            css.append(f"letter-spacing:{spacing:g}pt")
        align = f.alignment(p)
        if align:
            css.append(f"text-align:{align}")
        border = f.border_bottom(p)
        if border:
            width, space, bcolor = border
            css[4] = f"padding-bottom:{space:g}pt"
            css += [f"border-bottom:{width:g}pt solid {bcolor}", f"margin-bottom:{sp['after']:g}pt"]
        if p.style is not None and p.style.name.lower().startswith(("heading", "title")):
            css.append("break-after:avoid")

        marker = ""
        if numbering:
            n = counters[(id(numbering))] = counters.get(id(numbering), 0) + 1
            if numbering["format"] == "bullet":
                symbol = numbering["text"] or "•"
                symbol = "•" if ord(symbol[0]) >= 0xF000 or symbol in ("·", "\uf0b7") else symbol
            else:
                symbol = numbering["text"].replace("%1", str(n)) if "%1" in numbering["text"] else f"{n}."
            hang = max(-first, 12.0)
            marker = (f'<span style="display:inline-block;width:{hang:g}pt;text-indent:0">'
                      f"{html.escape(symbol)}</span>")

        inner = "".join(_run_html(f, p, item) if not isinstance(item, Hyperlink) else
                        f'<a href="{html.escape(item.url or "")}">{"".join(_run_html(f, p, r) for r in item.runs)}</a>'
                        for item in p.iter_inner_content())
        out.append(f'<div data-font="{html.escape(font)}" data-fallback="{FONT_FALLBACKS.get(font.lower(), "")}" '
                   f'style="{";".join(css)}">{marker}{inner or "&nbsp;"}</div>')
    return ("<!DOCTYPE html><html><head><meta charset=\"utf-8\"><style>"
            "body{margin:0;color:#000;-webkit-print-color-adjust:exact}"
            "div{margin:0;orphans:2;widows:2}a{color:inherit;text-decoration:inherit}"
            "</style></head><body>" + "".join(out) + "</body></html>")


def _run_html(f: _Formats, p, run) -> str:
    text = html.escape(run.text).replace("\t", "&emsp;").replace("\n", "<br>")
    if not text:
        return ""
    base_font, base_size = f.font(p), f.size(p)
    css = []
    font, size = f.font(p, run), f.size(p, run)
    if font != base_font:
        css.append(f"font-family:{_font_css(font)}")
    if size != base_size:
        css.append(f"font-size:{size:g}pt")
    bold, italic = f.flag(p, run, "w:b"), f.flag(p, run, "w:i")
    if bold != f.flag(p, None, "w:b"):
        css.append("font-weight:" + ("bold" if bold else "normal"))
    if italic != f.flag(p, None, "w:i"):
        css.append("font-style:" + ("italic" if italic else "normal"))
    if run.underline:
        css.append("text-decoration:underline")
    color = f.color(p, run)
    if color and color != f.color(p):
        css.append(f"color:{color}")
    return f'<span style="{";".join(css)}">{text}</span>' if css else text
