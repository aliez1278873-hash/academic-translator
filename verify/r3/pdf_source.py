"""Independent PDF ledger. No application code or translation artifacts are inputs."""
import argparse
import hashlib
import json
import subprocess
from importlib.metadata import version
from pathlib import Path

from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LAParams, LTAnno, LTChar, LTCurve, LTFigure, LTImage, LTTextLine
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pypdf import PdfReader


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, obj):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        if path.suffix == ".jsonl":
            for row in obj:
                print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=out)
        else:
            json.dump(obj, out, ensure_ascii=False, indent=2)


def walk(node):
    yield node
    if hasattr(node, "__iter__"):
        for child in node:
            yield from walk(child)


class Ledger(PDFPageAggregator):
    """Attach text-show sequence, font CID and paint ordinal before layout analysis."""
    def begin_page(self, page, ctm):
        super().begin_page(page, ctm)
        self.shows = self.ordinal = 0

    def render_string(self, *args):
        self.shows += 1
        self.offset = 0
        super().render_string(*args)

    def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate):
        advance = super().render_char(matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate)
        g = self.cur_item._objs[-1]
        self.ordinal += 1
        self.offset += 1
        g.origin = dict(show=self.shows, index=self.offset, cid=cid, ordinal=self.ordinal,
                        figures=[x.name for x in [*self._stack, self.cur_item] if isinstance(x, LTFigure)])
        return advance


def extract(pdf, dest):
    reader = PdfReader(pdf)
    dest.mkdir(parents=True, exist_ok=False)
    meta = dict(pdf_sha256=digest(pdf), pages=[], dpi=216,
                coordinates="top-left PDF points, xyxy, half-open spans",
                tools={k: version(k) for k in ("pdfminer.six", "pypdf")})
    meta["tools"]["poppler"] = subprocess.run(["pdftoppm", "-v"], check=True,
        capture_output=True, text=True).stderr.splitlines()[0]
    manager = PDFResourceManager()
    device = Ledger(manager, laparams=LAParams(all_texts=True))
    interpreter = PDFPageInterpreter(manager, device)
    glyphs, lines, graphics = [], [], []
    with pdf.open("rb") as f:
        for n, page in enumerate(PDFPage.get_pages(f), 1):
            other = reader.pages[n - 1]
            if other.rotation or other.cropbox != other.mediabox or other.user_unit != 1:
                raise ValueError(f"page {n}: validate coordinate transform for cropped, rotated or scaled pages first")
            interpreter.process_page(page)
            layout = device.get_result()
            elements = list(walk(layout))
            def box(x):
                return [round(v, 4) for v in (x.x0, layout.height-x.y1, x.x1, layout.height-x.y0)]
            rows = sorted((r for r in elements if isinstance(r, LTTextLine)),
                          key=lambda r: (round(layout.height-r.y1, 1), r.x0))
            start = len(glyphs)
            for i, row in enumerate(rows, 1):
                key = f"L{n:02}-{i:03}"
                raw, ids = "", []
                for g in row:
                    value = g.get_text().rstrip("\n")
                    if not value:
                        continue
                    if isinstance(g, LTChar):
                        gid = f"G{n:02}-{g.origin['ordinal']:05}"
                        ids.append(gid)
                        glyphs.append(dict(id=gid, page=n, line=key, raw=value,
                            range=[len(raw), len(raw)+len(value)], box=box(g), font=g.fontname,
                            size=round(g.size, 4), base=round(layout.height-g.matrix[5], 4), **g.origin))
                    elif not isinstance(g, LTAnno):
                        raise ValueError("unexpected line item")
                    raw += value
                if ids:
                    lines.append(dict(id=key, page=n, raw=raw, box=box(row), glyphs=ids))
            if len(glyphs)-start != device.ordinal:
                raise ValueError(f"page {n}: unassigned raw glyphs")
            shapes = [x for x in elements if isinstance(x, (LTFigure, LTImage, LTCurve))]
            graphics.extend(dict(id=f"D{n:02}-{i:04}", page=n, kind=type(x).__name__, box=box(x))
                            for i, x in enumerate(shapes, 1))
            pic = dest/f"p{n}.png"
            subprocess.run(["pdftoppm", "-f", str(n), "-l", str(n), "-r", "216",
                            "-png", "-singlefile", str(pdf), str(pic.with_suffix(""))], check=True)
            save(dest/f"p{n}.json", dict(page=n, secondary_text=other.extract_text()))
            meta["pages"].append(dict(page=n, width=layout.width, height=layout.height,
                page_ref=page.pageid, stream_refs=[s.objid for s in page.contents],
                glyphs=device.ordinal, text_shows=device.shows, shapes=len(shapes), image_sha256=digest(pic)))
    device.close()
    if len(reader.pages) != len(meta["pages"]) or meta["pdf_sha256"] != digest(pdf):
        raise ValueError("PDF identity or page count mismatch")
    save(dest/"glyphs.jsonl", sorted(glyphs, key=lambda x:x["id"]))
    save(dest/"lines.jsonl", lines)
    save(dest/"graphics.jsonl", graphics)
    save(dest/"document.json", meta)
    print(meta["pdf_sha256"], len(glyphs), "glyphs", len(lines), "lines", len(graphics), "graphics")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("pdf", type=Path)
    p.add_argument("source_directory", type=Path)
    args = p.parse_args()
    extract(args.pdf, args.source_directory)
