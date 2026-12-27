"""Build two size-bounded PDFs and a portable input for the browser helper."""

import json
import os
from base64 import b64encode
from io import BytesIO
from pathlib import Path

from PIL import Image
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from appeal import KINDS, PROFILE, Problem, date, drafts, missing

rl_config.useA85 = 0
folder = Path(os.getenv("FONT_DIR", "/usr/share/fonts/truetype/dejavu"))
for n, suf in (("Base", ""), ("Bold", "-Bold")):
    pdfmetrics.registerFont(TTFont(n, str(folder / f"DejaVuSans{suf}.ttf")))
titles = dict(
    receipt="Meta acknowledgement",
    complaint="Complaint submitted to Meta",
    reply="Reply from Meta",
    notice="Instagram account notice",
)
limits = (3880000, 945000)
INK = "#152C42"
TEAL = "#09645F"
SLATE = "#455C71"


def makepdf(c, images, support, width, quality):
    out = BytesIO()
    pdf = canvas.Canvas(out, pagesize=(540, 770), pageCompression=1, pdfVersion=(1, 4))
    u = "@" + c["user"]
    title = "Supporting information" if support else "Complaint and correspondence"
    pdf.setTitle(title + " | " + u)
    pdf.setCreator("Appeal Desk")
    pdf.setAuthor("")

    def line(x, y, msg, size=10, bold=False, color=INK, right=False):
        pdf.setFillColor(colors.HexColor(color))
        font = "Bold" if bold else "Base"
        while pdfmetrics.stringWidth(msg, font, size) > 540 - 68 and size > 6:
            size -= 0.5
        pdf.setFont(font, size)
        (pdf.drawRightString if right else pdf.drawString)(x, y, msg)

    def rule(y):
        pdf.setStrokeColor(colors.HexColor("#CAD8DD"))
        pdf.setLineWidth(0.85)
        pdf.line(34, y, 506, y)

    def header(h, label, i):
        pdf.setPageSize((540, h))
        pdf.bookmarkPage(str(i))
        pdf.addOutlineEntry(label, str(i))
        line(34, h - 31, "INSTAGRAM    /    " + u, 8.6, True, TEAL)
        line(506, h - 31, c["ticket"], 8.3, True, TEAL, True)
        rule(h - 44)
        line(34, h - 74, label, 18, True)
        rule(43)
        line(
            34,
            25,
            "Account holder statement"
            if support and i == 1
            else "Account holder evidence",
            8.7,
            False,
            SLATE,
        )
        line(506, 25, f"{i}  /  {len(images) + 1}", 9, True, SLATE, True)

    d = drafts(c)
    lines = []
    if support:
        lines.append(("Account holder’s statement", d["why"]))
        lines.append(("Relief requested", d["relief"]))
    else:
        lines.append(("Account holder’s summary", d["brief"]))
        from itertools import groupby

        captions = []
        for k, items in groupby(enumerate(images, 2), key=lambda x: x[1]["kind"]):
            pages = [i for i, item in items]
            refs = (
                f"Page {pages[0]}"
                if len(pages) == 1
                else f"Pages {pages[0]} to {pages[-1]}"
            )
            captions.append(refs + "     " + titles[k])
        order = "\n\n".join(captions)
        lines.append(("Screenshots supplied", order))
    labels = [("Profile", PROFILE.format(c["user"]))]
    if c.get("name"):
        labels.insert(0, ("Account holder", c["name"]))
    for k, l in (
        ("disabled", "Disabled"),
        ("complaint", "Complaint filed"),
        ("reply", "Meta responded"),
    ):
        if c.get(k):
            labels.append((l, date(c[k]).strftime("%d %B %Y")))
    if not c.get("reply") and c.get("response") == "none":
        labels.append(("Meta response", "No reply reported"))
    if (
        not support
        and not any(i["kind"] == "reply" for i in images)
        and c.get("response") != "none"
    ):
        lines.append(
            (
                "Evidence note",
                "No separate image was labelled as the reply. Check the correspondence for the relevant response.",
            )
        )
    for fs in (11.1, 10.7, 10.2, 9.8, 9.3, 8.9, 8.5):
        rows = []
        y = 770 - 111
        for k, val in labels:
            rows.append((34, y, k, 9.4, True, SLATE))
            for seg in simpleSplit(val, "Base", 10.3, 338):
                rows.append((161, y, seg, 10.3, False, INK))
                y -= 16
            y -= 6
        for heading, body in lines:
            y -= 14
            rows.append((34, y, heading, 12.7, True, TEAL))
            y -= 23
            for p in body.split("\n\n"):
                for seg in simpleSplit(p, "Base", fs, 471):
                    rows.append((34, y, seg, fs, False, INK))
                    y -= fs * 1.51
                y -= 8
        if y >= 41:
            break
    if y < 41:
        raise Problem("Shorten the note so the statement fits on one page.")
    if any(
        pdfmetrics.stringWidth(row[2], "Bold" if row[4] else "Base", row[3])
        > 507 - row[0]
        for row in rows
    ):
        raise Problem("A very long word would be cut off. Shorten the note or name.")
    header(770, title, 1)
    for row in rows:
        line(*row)
    pdf.showPage()
    for n, p in enumerate(images, 2):
        with Image.open(BytesIO(p["data"])) as img:
            img.thumbnail((width, width * 3), Image.Resampling.LANCZOS)
            packed = BytesIO()
            img.save(packed, "JPEG", quality=quality, optimize=True)
            packed.seek(0)
            scale = min(472 / img.width, 1110 / img.height)
            w = img.width * scale
            h = img.height * scale
            H = max(530, h + 156)
            header(H, titles[p["kind"]], n)
            pdf.drawImage(
                ImageReader(packed),
                (540 - w) / 2,
                59 + (H - h - 156) / 2,
                width=w,
                height=h,
            )
            pdf.showPage()
    pdf.save()
    return out.getvalue()


def build(c, images):
    need = missing(c, images)
    if need:
        raise Problem("Please supply " + ", ".join(m[1] for m in need) + ".")
    by_type = sorted(images, key=lambda p: KINDS.index(p["kind"]))
    groups = (
        [p for p in by_type if p["kind"] != "notice"],
        [p for p in by_type if p["kind"] == "notice"],
    )
    files = []
    for i, items in enumerate(groups):
        # Keep original aspect ratio and all edges. Aim for < 1 MB where practical.
        best = None
        settings = [(1150, 84), (925, 79), (790, 73), (695, 68), (610, 62), (530, 57)]
        for w, q in settings:
            pdf = makepdf(c, items, bool(i), w, q)
            if len(pdf) <= limits[i]:
                if best is None:
                    best = pdf
                if len(pdf) < 945000 or not i and w <= 790:
                    best = pdf
                    break
        if not best:
            raise Problem(
                "Too many large screenshots. Remove repeated pages and try again."
            )
        files.append(best)
    vals = drafts(c)
    vals.update(
        ticket=c["ticket"], platform="Instagram", url="https://www.instagram.com/"
    )
    for k in ("reply", "complaint"):
        if c.get(k):
            vals[k] = c[k]
    if c.get("contact"):
        vals["contact"] = c["contact"]
    case = {
        "format": "appeal-desk-1",
        "user": c["user"],
        "fields": vals,
        "files": [b64encode(b).decode("ascii") for b in files],
    }
    return files + [
        json.dumps(case, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ]
