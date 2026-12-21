"""Signed PDF reports for operators, authorities, auditors and courts.

Written for people who are not technical. A report opens with what it found in plain sentences, then the figures, then the detail.
Money is written the way it is read ("71,223,000 FCFA"), numbers are never shown (only CheckAm's code for them), and every page names
who prepared the report and for which organisation, so a copy can always be traced back to a person.

A ReportBuilder collects what a report says (headings, sentences, key figures, bars, tables). One PdfRenderer draws it, so every
report has the same look. The last page tells the reader how to confirm that the report is genuine and unchanged: a SHA-256 of the
content, a signature made with the service key, and an address where anyone can check both. Each issued report is recorded (who
asked, when, for whom, the hash) so that confirmation does not depend on holding the file.

A report is written in English or French (Words). Each language is a document of its own, with its own number and signature.

Four kinds exist: a case file for one number or link, the record of a single check, a summary for a period, and the weekly report that
each partner organisation gets without asking (weekly.py)."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.platypus.doctemplate import NextPageTemplate

from . import access, accuracy, advice, config, store

INK = colors.HexColor("#0f1620")
AMBER = colors.HexColor("#c77d00")
GREY = colors.HexColor("#586373")
LINE = colors.HexColor("#d7d2c6")
TINT = colors.HexColor("#f6f4ef")
RED = colors.HexColor("#c2412d")
GOLD = colors.HexColor("#d9a21b")
GREEN = colors.HexColor("#2f7d57")
VERIFY_BASE = "https://checkam.me/verify/report/"
MESSAGE_WIDTHS = [0.18, 0.17, 0.65]
MONTHS = {"en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"),
          "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")}
LABEL_FR = {"admin": "Administration", "analyst": "Équipe CheckAm", "regulator": "Autorité", "operator": "Équipe fraude de l'opérateur", "judge": "Jury", "api_client": "Client API"}
LANGS = ("en", "fr")


class Words:
    """What changes with the language of a report: sentences, dates, numbers and money. Words(lang)(english, french) picks one."""
    ANSWER = {"scam": ("Scam", "Arnaque"), "suspicious": ("Be careful", "Prudence"), "looks_genuine": ("Looks genuine", "Semble authentique"),
              "genuine": ("Looks genuine", "Semble authentique"), "cant_tell": ("Could not tell", "Impossible à dire")}
    STATE = {"new": "Nouveau", "investigating": "En cours", "blocked": "Bloqué", "cleared": "Classé", "low": "Basse", "normal": "Normale", "high": "Haute", "urgent": "Urgente"}

    def __init__(self, lang: str = "en"):
        self.lang = lang if lang in LANGS else "en"

    def __call__(self, en, fr):
        return fr if self.lang == "fr" else en

    def num(self, n) -> str:
        """72,000 in English, 72 000 in French with a space that never breaks over two lines."""
        out = f"{int(n or 0):,}"
        return out.replace(",", "\u00a0") if self.lang == "fr" else out

    def fcfa(self, n) -> str:
        return self.num(n) + self(" FCFA", "\u00a0FCFA")

    def day(self, iso: str) -> str:
        y, m, d = int(iso[:4]), int(iso[5:7]), int(iso[8:10])
        return f"{'1er' if d == 1 and self.lang == 'fr' else d} {MONTHS[self.lang][m - 1]} {y}"

    def answer(self, verdict: str) -> str:
        return self(*self.ANSWER.get(verdict, (verdict, verdict)))

    def word(self, state: str) -> str:
        return self(state.capitalize(), self.STATE.get(state, state.capitalize()))

    def role(self, role: str) -> str:
        return self(access.LABEL.get(role, ""), LABEL_FR.get(role, ""))

    @property
    def messages_head(self) -> list[str]:
        return self(["Date", "Answer given", "Message (personal details hidden)"], ["Date", "Réponse donnée", "Message (données personnelles masquées)"])

    def message(self, r) -> list[str]:
        return [self.day(r["created"]), self.answer(r["verdict"]), r["masked_text"][:300]]


def short_name(name: str) -> str:
    """One name in full and the others as an initial with a full stop: 'Kum Donalsien Akwo' becomes 'Kum D. A.'."""
    parts = [p for p in (name or "").replace(".", " ").split() if p]
    if not parts:
        return "CheckAm"
    return " ".join([parts[0]] + [p[0].upper() + "." for p in parts[1:]])


def plain(kind: str) -> str:
    return (kind or "").replace("_", " ").capitalize()


@dataclass
class Block:
    kind: str                      # heading | text | facts | table | note | tiles | bars | lead | bullets
    text: str = ""
    rows: list = field(default_factory=list)
    widths: list | None = None


class ReportBuilder:
    """Collects what a report says. It knows nothing about how a page looks."""

    def __init__(self, kind: str, title: str, subject: str, audience: str = "", lang: str = "en"):
        self.kind, self.title, self.subject, self.audience, self.lang = kind, title, subject, audience, Words(lang).lang
        self.blocks: list[Block] = []

    def _add(self, b: Block) -> "ReportBuilder":
        self.blocks.append(b)
        return self

    def heading(self, text: str): return self._add(Block("heading", text))
    def text(self, text: str): return self._add(Block("text", text))
    def lead(self, text: str): return self._add(Block("lead", text))
    def note(self, text: str): return self._add(Block("note", text))
    def bullets(self, items: list[str]): return self._add(Block("bullets", rows=[[x] for x in items if x]))

    def facts(self, pairs: list[tuple[str, str]]):
        return self._add(Block("facts", rows=[[k, "" if v is None else str(v)] for k, v in pairs]))

    def tiles(self, pairs: list[tuple[str, str]]):
        return self._add(Block("tiles", rows=[[k, str(v)] for k, v in pairs]))

    def bars(self, rows: list[tuple[str, int]], tone: str = "amber"):
        return self._add(Block("bars", text=tone, rows=[[str(k), int(v)] for k, v in rows]))

    def table(self, header: list[str], rows: list[list], widths: list[float] | None = None):
        return self._add(Block("table", rows=[header] + [["" if c is None else str(c) for c in r] for r in rows], widths=widths))

    def content_hash(self) -> str:
        body = json.dumps([self.kind, self.title, self.subject, [(b.kind, b.text, b.rows) for b in self.blocks]], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()


def sign(report_id: str, sha: str) -> str:
    return hmac.new(config.SECRET.encode(), f"report|{report_id}|{sha}".encode(), hashlib.sha256).hexdigest()[:32]


def code_of(sha: str) -> str:
    """The verification code printed on a report: the first 16 characters of its fingerprint, in groups a person can type."""
    return "-".join(sha[i:i + 4] for i in range(0, 16, 4)).upper()


def confirm(report_id: str, sha: str) -> dict:
    """Is this a report CheckAm issued, with exactly this content? sha is the full fingerprint (from the QR code) or the 16-character
    code printed on the page. Answers only yes or no and what the record says."""
    row = store.report_get(report_id)
    given = sha.replace("-", "").lower()
    held = (row or {}).get("sha256") or ""
    ok = bool(row) and len(given) in (16, 64) and hmac.compare_digest(held[:len(given)], given) and hmac.compare_digest(sign(report_id, held), row["signature"])
    return {"genuine": ok, "issued": row["created"] if ok else None, "kind": row["kind"] if ok else None, "subject": row["subject"] if ok else None,
            "issued_to": (row.get("issued_org") or "") if ok else None}


def confirm_page(report_id: str, found: dict, lang: str = "en") -> str:
    """What a person sees at the address printed on the last page of a report."""
    L, ok = Words(lang), found["genuine"]
    kinds = {"weekly": L("Weekly report", "Rapport hebdomadaire"), "period": L("Fraud summary", "Synthèse des fraudes"), "case_file": L("Case file", "Dossier d'enquête"),
             "check": L("Record of one check", "Relevé d'une vérification")}
    title = L("This report is genuine", "Ce rapport est authentique") if ok else L("This report could not be confirmed", "Ce rapport n'a pas pu être confirmé")
    text = L("CheckAm issued it, and this is the content that was signed.", "CheckAm l'a émis et il s'agit bien du contenu signé.") if ok else \
        L("No report with this reference and this verification code was issued by CheckAm. Check both against the last page and try again. If it still fails, do not rely on the document.",
          "Aucun rapport portant cette référence et ce code de vérification n'a été émis par CheckAm. Vérifiez-les sur la dernière page et réessayez. Si cela échoue encore, ne vous fiez pas au document.")
    rows = [(L("Reference", "Référence"), report_id)] + ([(L("Kind", "Type"), kinds.get(found["kind"], found["kind"])), (L("Issued", "Émis le"), L.day(found["issued"])),
                                                         (L("Issued to", "Émis pour"), access.org_label(found.get("issued_to") or "") or "-"), (L("Covers", "Porte sur"), found.get("subject") or "-")] if ok else [])
    table = "".join(f"<dt>{escape(k)}</dt><dd>{escape(v)}</dd>" for k, v in rows)
    return _page(L.lang, title, "#1f6b47" if ok else "#a83224", f"<p>{text}</p><dl>{table}</dl>")


def ask_code_page(report_id: str, lang: str = "en") -> str:
    """The address typed from a report without its code: ask for the code printed beside it."""
    L = Words(lang)
    form = (f'<p>{escape(L("Type the verification code printed on the last page of report", "Saisissez le code de vérification imprimé à la dernière page du rapport"))} {escape(report_id)}.</p>'
            f'<form method="get"><input name="code" required minlength="16" maxlength="19" autocomplete="off" placeholder="XXXX-XXXX-XXXX-XXXX" '
            f'style="font:inherit;padding:10px 12px;width:100%;max-width:300px;box-sizing:border-box;border:1px solid #b9b3a6;border-radius:6px;text-transform:uppercase"> '
            f'<button style="font:inherit;padding:10px 16px;margin-top:10px;background:#0f1620;color:#fff;border:0;border-radius:6px">{escape(L("Verify", "Vérifier"))}</button></form>')
    return _page(L.lang, L("Verify a CheckAm report", "Vérifier un rapport CheckAm"), "#0f1620", form)


def _page(lang: str, title: str, tone: str, body: str) -> str:
    return f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>{escape(title)} | CheckAm</title>
<style>body{{margin:0;background:#f5f3ee;color:#0f1620;font:17px/1.55 "Segoe UI",Roboto,Arial,sans-serif}}header{{background:#0f1620;color:#fff;padding:16px 20px;font-weight:700;font-size:20px;border-bottom:4px solid #f5a524}}header b{{color:#f5a524}}
main{{max-width:620px;margin:0 auto;padding:36px 20px}}h1{{font-size:28px;line-height:1.2;margin:0 0 12px;color:{tone}}}dl{{display:grid;grid-template-columns:max-content 1fr;gap:8px 20px;margin:24px 0}}dt{{color:#586373}}dd{{margin:0;font-weight:600;overflow-wrap:anywhere}}a{{color:#0f1620}}</style></head>
<body><header>Check<b>Am</b></header><main><h1>{escape(title)}</h1>{body}<p><a href="/">checkam.me</a></p></main></body></html>"""


class PdfStyle:
    def __init__(self):
        self.h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=INK, spaceBefore=16, spaceAfter=7, keepWithNext=1)
        self.body = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=15, textColor=INK, alignment=TA_LEFT, spaceAfter=7)
        self.lead = ParagraphStyle("lead", parent=self.body, fontSize=11.5, leading=17, spaceAfter=9)
        self.small = ParagraphStyle("small", parent=self.body, fontSize=8, leading=11, textColor=GREY)
        self.cell = ParagraphStyle("cell", parent=self.body, fontSize=9, leading=12, spaceAfter=0)
        self.cellb = ParagraphStyle("cellb", parent=self.cell, fontName="Helvetica-Bold")
        self.head = ParagraphStyle("head", parent=self.cell, fontName="Helvetica-Bold", textColor=colors.white)
        self.bullet = ParagraphStyle("bullet", parent=self.body, leftIndent=12, bulletIndent=2, spaceAfter=4)
        self.note = ParagraphStyle("note", parent=self.body, fontSize=9, leading=13, textColor=GREY, leftIndent=8, borderPadding=7, backColor=TINT)
        self.cover_title = ParagraphStyle("ct", fontName="Helvetica-Bold", fontSize=28, leading=33, textColor=INK, spaceAfter=8)
        self.cover_sub = ParagraphStyle("cs", fontName="Helvetica", fontSize=13, leading=18, textColor=GREY, spaceAfter=4)
        self.tile_v = ParagraphStyle("tv", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=INK)
        self.tile_k = ParagraphStyle("tk", fontName="Helvetica", fontSize=8.5, leading=11, textColor=GREY)


class BarChart(Flowable):
    """Horizontal bars with the value at the end of each. Drawn directly, so it needs no image."""

    def __init__(self, rows, width, tone="amber", num=lambda v: f"{v:,}"):
        super().__init__()
        self.num = num
        self.rows, self.w = rows, width
        self.fill = {"amber": AMBER, "red": RED, "green": GREEN}.get(tone, AMBER)
        self.h = 7 * mm * max(1, len(rows))

    def wrap(self, aw, ah):
        return self.w, self.h

    def draw(self):
        c, top = self.canv, max([r[1] for r in self.rows] + [1])
        label_w, val_w = 52 * mm, 18 * mm
        track = self.w - label_w - val_w
        for i, (label, v) in enumerate(self.rows):
            y = self.h - (i + 1) * 7 * mm + 1.5 * mm
            c.setFillColor(INK)
            c.setFont("Helvetica", 9)
            c.drawString(0, y + 1, label[:34])
            c.setFillColor(TINT)
            c.rect(label_w, y, track, 4.5 * mm, stroke=0, fill=1)
            c.setFillColor(self.fill)
            c.rect(label_w, y, max(0.6, track * v / top), 4.5 * mm, stroke=0, fill=1)
            c.setFillColor(INK)
            c.setFont("Helvetica-Bold", 9)
            c.drawString(label_w + track + 2 * mm, y + 1, self.num(v))


class NumberedCanvas(pdfcanvas.Canvas):
    """Draws 'Page x of y' on every page, which needs the page count, so pages are held until the end."""

    def __init__(self, *a, footer=None, **k):
        super().__init__(*a, **k)
        self._pages, self._footer = [], footer

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        n = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            if self._pageNumber > 1 and self._footer:
                self._footer(self, self._pageNumber, n)
            super().showPage()
        super().save()


class PdfRenderer:
    def __init__(self, report: ReportBuilder, who: dict, report_id: str, sha: str, signature: str, when: str):
        self.r, self.who, self.id, self.sha, self.sig, self.when = report, who, report_id, sha, signature, when
        self.s, self.L = PdfStyle(), Words(report.lang)

    @property
    def marking(self) -> str:
        """The handling mark on every page, in the FIRST Traffic Light Protocol (TLP 2.0) that fraud and CERT teams use."""
        return self.L("TLP:AMBER  Recipient organisation only", "TLP:AMBER  Organisation destinataire uniquement")

    def _mark(self, c, x, y, right=False):
        c.setFont("Helvetica-Bold", 7.5)
        text = self.marking
        w = c.stringWidth(text, "Helvetica-Bold", 7.5) + 6 * mm
        x0 = x - w if right else x
        c.setFillColor(colors.black)
        c.rect(x0, y - 1.6 * mm, w, 5 * mm, stroke=0, fill=1)
        c.setFillColor(colors.HexColor("#ffc000"))  # the TLP amber
        c.drawString(x0 + 3 * mm, y, text)

    def _footer(self, c, page, pages):
        c.saveState()
        c.setStrokeColor(LINE)
        c.line(18 * mm, 16 * mm, A4[0] - 18 * mm, 16 * mm)
        self._mark(c, 18 * mm, 10.5 * mm)
        c.setFont("Helvetica", 8)
        c.setFillColor(GREY)
        c.drawRightString(A4[0] - 18 * mm, 10.5 * mm, self.L(f"{self.id}   |   Page {page} of {pages}", f"{self.id}   |   Page {page} sur {pages}"))
        c.restoreState()

    def _cover(self, c, doc):
        c.saveState()
        c.setFillColor(INK)
        c.rect(0, A4[1] - 16 * mm, A4[0], 16 * mm, stroke=0, fill=1)
        c.setFillColor(AMBER)
        c.rect(0, A4[1] - 17.5 * mm, A4[0], 1.5 * mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(18 * mm, A4[1] - 10.5 * mm, "CheckAm")
        c.setFont("Helvetica", 8.5)
        c.drawRightString(A4[0] - 18 * mm, A4[1] - 10.5 * mm, self.L("Fraud intelligence for Cameroon", "Analyse de la fraude pour le Cameroun"))
        self._mark(c, 18 * mm, 12 * mm)
        c.restoreState()

    def _table(self, b: Block):
        s = self.s
        data = [[Paragraph(escape(c), s.head) for c in b.rows[0]]] + [[Paragraph(escape(c), s.cell) for c in row] for row in b.rows[1:]]
        width = A4[0] - 36 * mm
        cols = [width * w for w in b.widths] if b.widths else [width / len(b.rows[0])] * len(b.rows[0])
        t = Table(data, colWidths=cols, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), INK), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, TINT]),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        return t

    def _facts(self, b: Block):
        s = self.s
        data = [[Paragraph(escape(k), s.cellb), Paragraph(escape(v), s.cell)] for k, v in b.rows]
        width = A4[0] - 36 * mm
        t = Table(data, colWidths=[width * 0.32, width * 0.68])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        return t

    def _tiles(self, b: Block):
        s = self.s
        width = (A4[0] - 36 * mm) / 3
        data = [[[Paragraph(escape(v), s.tile_v), Paragraph(escape(k), s.tile_k)] for k, v in b.rows[i:i + 3]] + [""] * (3 - len(b.rows[i:i + 3])) for i in range(0, len(b.rows), 3)]
        t = Table(data, colWidths=[width] * 3)
        t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.25, LINE), ("INNERGRID", (0, 0), (-1, -1), 0.25, LINE), ("BACKGROUND", (0, 0), (-1, -1), TINT),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 9)]))
        return t

    def _control(self):
        """Reference, issue date and how to confirm the copy is authentic: scan the code, or type the address and the code."""
        from reportlab.graphics.barcode.qr import QrCodeWidget
        from reportlab.graphics.shapes import Drawing
        s, L = self.s, self.L
        q = QrCodeWidget(f"{VERIFY_BASE}{self.id}?sha={self.sha}")
        x0, y0, x1, y1 = q.getBounds()
        size = 26 * mm
        d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
        d.add(q)
        rows = [[L("Reference", "Référence"), self.id], [L("Issued", "Émis le"), self.when],
                [L("Verify at", "Vérifier sur"), VERIFY_BASE.replace("https://", "") + self.id], [L("Verification code", "Code de vérification"), code_of(self.sha)]]
        facts = Table([[Paragraph(escape(k), s.cellb), Paragraph(escape(v), s.cell)] for k, v in rows], colWidths=[38 * mm, A4[0] - 36 * mm - 38 * mm - 32 * mm])
        facts.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        box = Table([[facts, d]], colWidths=[A4[0] - 36 * mm - 32 * mm, 32 * mm])
        box.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        return box

    def render(self) -> bytes:
        s, r, L = self.s, self.r, self.L
        buf = io.BytesIO()
        doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=24 * mm, bottomMargin=24 * mm,
                              title=r.title, author="CheckAm", subject=r.subject, lang=r.lang)
        frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")
        doc.addPageTemplates([PageTemplate(id="cover", frames=[frame], onPage=self._cover), PageTemplate(id="body", frames=[frame])])
        w = self.who
        flow = [Spacer(1, 42 * mm), Paragraph(escape(r.title), s.cover_title), Paragraph(escape(r.subject), s.cover_sub), Spacer(1, 12 * mm)]
        label = L.role(w.get("role", ""))
        org = access.org_label(w.get("org") or "")
        audience = r.audience or L("Official use", "Usage officiel")
        rows = [[L("Prepared for", "Préparé pour"), audience]]
        if org and org.lower() not in audience.lower():  # the requester's organisation, said once
            rows.append([L("Requested by", "Demandé par"), f"{org} ({label})" if label else org])
        rows += [[L("Prepared by", "Préparé par"), short_name(w.get("name", ""))], [L("Issued", "Émis le"), self.when], [L("Reference", "Référence"), self.id],
                 [L("Handling", "Diffusion"), L("TLP:AMBER. Share only within your organisation, with those who need it.", "TLP:AMBER. À ne partager qu'au sein de votre organisation, avec les personnes concernées.")]]
        flow.append(self._facts(Block("facts", rows=rows)))
        flow += [NextPageTemplate("body"), PageBreak()]
        n = 0
        width = A4[0] - 36 * mm
        for b in r.blocks:
            if b.kind == "heading":
                n += 1
                flow.append(Paragraph(f"{n}. {escape(b.text)}", s.h1))
            elif b.kind == "lead":
                flow.append(Paragraph(escape(b.text), s.lead))
            elif b.kind == "text":
                flow.append(Paragraph(escape(b.text), s.body))
            elif b.kind == "bullets":
                flow += [Paragraph(escape(row[0]), s.bullet, bulletText="\u2022") for row in b.rows] + [Spacer(1, 4)]
            elif b.kind == "note":
                flow += [Paragraph(escape(b.text), s.note), Spacer(1, 6)]
            elif b.kind == "facts":
                flow += [self._facts(b), Spacer(1, 6)]
            elif b.kind == "tiles":
                flow += [self._tiles(b), Spacer(1, 8)]
            elif b.kind == "bars" and b.rows:
                flow += [BarChart(b.rows, width, b.text, L.num), Spacer(1, 8)]
            elif b.kind == "table" and len(b.rows) > 1:
                flow += [self._table(b), Spacer(1, 8)]
            elif b.kind in ("table", "bars"):
                flow.append(Paragraph(L("Nothing to show for this period.", "Rien à afficher pour cette période."), s.small))
        flow.append(KeepTogether([Paragraph(L("Document control", "Contrôle du document"), s.h1), self._control()]))
        doc.build(flow, canvasmaker=lambda *a, **k: NumberedCanvas(*a, footer=self._footer, **k))
        return buf.getvalue()


def issue(report: ReportBuilder, email: str, name: str = "", org: str = "", role: str = "", scope: str = "all") -> tuple[str, bytes]:
    """Record the report as issued and draw it. Returns its number and the PDF."""
    rid = "R-" + secrets.token_hex(5).upper()
    sha = report.content_hash()
    at = datetime.now(timezone.utc)
    when = f"{Words(report.lang).day(at.date().isoformat())}, {at:%H:%M} UTC"
    signature = sign(rid, sha)
    store.report_add({"id": rid, "created": store.now(), "kind": report.kind, "subject": report.subject, "issued_to": email, "sha256": sha, "signature": signature,
                      "issued_name": name, "issued_org": org, "scope": scope, "lang": report.lang})
    pdf = PdfRenderer(report, {"name": name, "org": org, "role": role, "email": email}, rid, sha, signature, when).render()
    store.report_file_add(rid, pdf)  # the copy handed out is kept, so the same document can be opened again later
    return rid, pdf


# ---- the four kinds of report, built from stored records, in English or French ----------------------------------------------------------
def scheme_name(key: str, lang: str = "en") -> str:
    """The kind of scheme in the same words the person who checked saw."""
    label = advice.label(key, lang) if key in advice.SCHEMES else plain(key)
    return label[:1].upper() + label[1:]


def _answers(by: dict) -> dict:
    return {"scam": by.get("scam", 0), "suspicious": by.get("suspicious", 0), "genuine": by.get("looks_genuine", 0) + by.get("genuine", 0), "unsure": by.get("cant_tell", 0)}


def _operator_name(key: str, lang: str) -> str:
    return "Autre opérateur" if key == "other" and lang == "fr" else access.OPERATOR_NAMES.get(key, key.upper())


def case_file(code: str, kind: str, operator: str = "", lang: str = "en") -> ReportBuilder:
    L = Words(lang)
    rows = store.checks_with_number(code) if kind == "number" else store.checks_with_link(code)
    if operator:
        rows = [r for r in rows if store.in_scope(store.get_check(r["id"]), operator)]
    files = [w for w in store.watch_list(operator) if w["code"] == code and w["kind"] == kind]
    from .timeline import Timeline
    tl = Timeline.of([r["created"] for r in rows])
    number, n = kind == "number", len(rows)
    first, last = (L.day(d.isoformat()) if d else L("not seen yet", "pas encore vu") for d in (tl.first_seen, tl.last_seen))
    subject = f"{L('Phone number', 'Numéro de téléphone') if number else L('Link', 'Lien')} {code}"
    rep = ReportBuilder("case_file", L("Case file", "Dossier d'enquête"), subject, L("Fraud investigation", "Enquête sur une fraude"), lang)
    rep.heading(L("What this file is about", "Objet de ce dossier"))
    seen = L(f", first on {first} and most recently on {last}", f", la première fois le {first} et la dernière fois le {last}") if tl.first_seen and tl.last_seen else ""
    rep.lead(L(f"This file gathers everything CheckAm holds about one {'phone number' if number else 'link'}. People have asked CheckAm about it {L.num(n)} time{'s' if n != 1 else ''}{seen}.",
               f"Ce dossier réunit tout ce que CheckAm détient sur {'un numéro de téléphone' if number else 'un lien'}. CheckAm a été interrogé {L.num(n)} fois à ce sujet{seen}."))
    rep.tiles([(L("Times people asked about it", "Nombre de demandes"), L.num(n)), (L("In the last 7 days", "Ces 7 derniers jours"), tl.recent(7)),
               (L("In the 7 days before that", "Les 7 jours précédents"), tl.before_that(7))])
    rep.facts([(L("Subject", "Objet"), code + (L(" (CheckAm code for a phone number, the real number is not kept)", " (code CheckAm d'un numéro, le vrai numéro n'est pas conservé)") if number else "")),
               (L("First seen", "Vu la première fois"), first), (L("Last seen", "Vu la dernière fois"), last)])
    rep.heading(L("What the fraud team has done", "Ce que l'équipe fraude a fait"))
    rep.table(L(["Operator", "Status", "Priority", "Note", "Updated", "By"], ["Opérateur", "Statut", "Priorité", "Note", "Mis à jour", "Par"]),
              [[_operator_name(w["operator"], lang) if w["operator"] and w["operator"] != "all" else L("All", "Tous"), L.word(w["status"]), L.word(w.get("priority") or "normal"), w["note"],
                L.day(w["updated"]), short_name(w["updated_by"].split("@")[0])] for w in files],
              [0.12, 0.15, 0.12, 0.31, 0.14, 0.16])
    rep.heading(L("The messages people asked about", "Les messages soumis"))
    rep.table(L.messages_head, [L.message(r) for r in sorted(rows, key=lambda r: r["created"])], MESSAGE_WIDTHS)
    rep.note(L("Each line is one answer CheckAm gave to one person about one message. Several lines for the same number show that it is in use. They do not prove who holds it.",
               "Chaque ligne est une réponse donnée par CheckAm à une personne sur un message. Plusieurs lignes pour le même numéro montrent qu'il est utilisé. Elles ne prouvent pas à qui il appartient."))
    return rep


def _measured_line(verdict: str, L) -> str:
    m = accuracy.measured(verdict)
    if not m:
        return L("Not measured: this answer claims nothing either way", "Non mesuré : cette réponse n'affirme rien")
    pct = round(m["at_least"] * 100)
    return L(f"right at least {pct}% of the time ({m['right']} of {m['n']} in our tests)", f"justes au moins {pct} % du temps ({m['right']} sur {m['n']} dans nos tests)")


def check_report(check_id: str, lang: str = "en") -> ReportBuilder | None:
    c = store.check_detail(check_id)
    if not c:
        return None
    L = Words(lang)
    answer = L.answer(c["verdict"])
    rep = ReportBuilder("check", L("Record of one check", "Relevé d'une vérification"), L(f"Check {check_id}", f"Vérification {check_id}"), L("Evidence file", "Pièce de preuve"), lang)
    rep.heading(L("What happened", "Ce qui s'est passé"))
    rep.lead(L(f"On {L.day(c['created'])} a person asked CheckAm about a message. CheckAm answered: {answer}.",
               f"Le {L.day(c['created'])}, une personne a interrogé CheckAm sur un message. Réponse de CheckAm : {answer}."))
    rep.facts([(L("Check number", "Numéro de vérification"), c["id"]), (L("Date and time", "Date et heure"), c["created"].replace("T", " ")[:16]), (L("Answer given", "Réponse donnée"), answer),
               (L("Answers like this, when measured", "Réponses de ce type, mesurées"), _measured_line(c["verdict"], L)),
               (L("Language of the message", "Langue du message"), {"en": L("English", "Anglais"), "fr": L("French", "Français"), "pcm": "Pidgin"}.get(c["language"], c["language"])),
               (L("How it arrived", "Forme reçue"), L("A photo or screenshot", "Photo ou capture d'écran") if (c.get("channel") or "text") == "image" else L("Pasted text", "Texte collé")),
               (L("Operator named in the message", "Opérateur cité dans le message"), _operator_name(c.get("operator") or "other", lang)),
               (L("Kind of scheme", "Type d'arnaque"), scheme_name(c["scheme"], lang) if c.get("scheme") else L("None identified", "Aucun identifié")),
               (L("Amount the message asked for", "Montant demandé"), L.fcfa(c["amount_fcfa"]) if c.get("amount_fcfa") else L("no amount", "aucun montant"))])
    rep.heading(L("The message", "Le message"))
    rep.text(c["masked_text"])
    rep.heading(L("Numbers and links in it", "Numéros et liens présents"))
    rep.table(L(["Kind", "What it is"], ["Type", "Contenu"]),
              [[L("Phone number", "Numéro"), L(f"CheckAm code {n}", f"Code CheckAm {n}")] for n in c["numbers"]] + [[L("Link", "Lien"), h] for h in c["links"]], [0.25, 0.75])
    rep.note(L("The message is held only with personal details hidden. The signed answer given to the person can be confirmed from its own check page.",
               "Le message est conservé uniquement avec les données personnelles masquées. La réponse signée donnée à la personne peut être confirmée sur sa propre page de vérification."))
    return rep


def period(days: int, operator: str = "", lang: str = "en") -> ReportBuilder:
    L = Words(lang)
    a = store.analytics(days=days, operator=operator, since=store.day_before(days - 1))  # today is the last of the days
    ans = _answers(a["by_verdict"])
    flagged, total = ans["scam"] + ans["suspicious"], a["total"]
    name = _operator_name(operator, lang) if operator else L("All operators", "Tous les opérateurs")
    rep = ReportBuilder("period", L(f"{name} fraud summary", f"Synthèse des fraudes, {name}") if operator else L("National fraud summary", "Synthèse nationale des fraudes"),
                        L(f"The last {days} days. Scope: {name}", f"Les {days} derniers jours. Périmètre : {name}"),
                        L(f"{name} fraud team", f"Équipe fraude, {name}") if operator else L("Authority and desk briefing", "Autorités et équipe CheckAm"), lang)
    pct = round(100 * flagged / total) if total else 0
    top_scheme = scheme_name(a["top_schemes"][0]["key"], lang).lower() if a["top_schemes"] else ""
    asked = L.fcfa(a["kept_fcfa"])
    rep.heading(L("In short", "En bref"))
    if not total:
        rep.lead(L(f"No one asked CheckAm about a message that concerns {name if operator else 'any operator'} in the last {days} days.",
                   f"Personne n'a interrogé CheckAm sur un message concernant {name if operator else 'un opérateur'} ces {days} derniers jours."))
    else:
        s = "s" if total != 1 else ""
        rep.lead(L(f"In the last {days} days people asked CheckAm about {L.num(total)} message{s}{f' that concern {name}' if operator else ''}. {L.num(flagged)} of them ({pct}%) were scams or looked risky."
                   + (f" The most common kind of scheme was: {top_scheme}." if top_scheme else "")
                   + (f" Together the flagged messages asked for {asked}. This is the amount asked, not money lost." if a["kept_fcfa"] else ""),
                   f"Ces {days} derniers jours, CheckAm a été interrogé sur {L.num(total)} message{s}{f' concernant {name}' if operator else ''}. Arnaques ou messages à risque : {L.num(flagged)} ({pct} %)."
                   + (f" Type d'arnaque le plus fréquent : {top_scheme}." if top_scheme else "")
                   + (f" Ensemble, les messages signalés réclamaient {asked}. C'est le montant demandé, pas l'argent perdu." if a["kept_fcfa"] else "")))
    rep.tiles([(L("Messages checked", "Messages vérifiés"), L.num(total)), (L("Scams or risky", "Arnaques ou à risque"), L.num(flagged)), (L("Amount scammers asked for", "Montant réclamé par les escrocs"), asked),
               (L("Answered as a scam", "Réponse : arnaque"), L.num(ans["scam"])), (L("Answered be careful", "Réponse : prudence"), L.num(ans["suspicious"])),
               (L("Public alerts showing", "Alertes publiques en ligne"), L.num(a["alerts"]))])
    rep.heading(L("How the answers were split", "Répartition des réponses"))
    rep.bars([(L.answer("scam"), ans["scam"]), (L.answer("suspicious"), ans["suspicious"]), (L.answer("genuine"), ans["genuine"]), (L.answer("cant_tell"), ans["unsure"])], "amber")
    days_tbl: dict[str, int] = {}
    for r in a["by_day"]:
        if r["verdict"] in ("scam", "suspicious"):
            days_tbl[r["day"]] = days_tbl.get(r["day"], 0) + r["n"]
    rep.heading(L("Scams and risky messages, day by day", "Arnaques et messages à risque, jour par jour"))
    rep.bars([(L.day(d), n) for d, n in sorted(days_tbl.items())[-14:]], "red")
    rep.heading(L("Kinds of scheme seen", "Types d'arnaque observés"))
    rep.table([L("Kind of scheme", "Type d'arnaque"), "Messages"], [[scheme_name(x["key"], lang), L.num(x["n"])] for x in a["top_schemes"]], [0.75, 0.25])
    rep.heading(L("Numbers reported most often", "Numéros les plus signalés"))
    rep.text(L("Phone numbers are never printed. Each is shown as a CheckAm code that always stands for the same number.",
               "Les numéros de téléphone ne sont jamais imprimés. Chacun est remplacé par un code CheckAm, toujours le même pour un même numéro."))
    rep.table(L(["Code for the number", "Times reported"], ["Code du numéro", "Signalements"]), [[x["key"], L.num(x["n"])] for x in a["top_numbers"]], [0.75, 0.25])
    if not operator:
        rep.heading(L("Operator by operator", "Opérateur par opérateur"))
        rep.table(L(["Operator", "Messages checked", "Scams or risky"], ["Opérateur", "Messages vérifiés", "Arnaques ou à risque"]),
                  [[_operator_name(k, lang), L.num(v["checks"]), L.num(v["flagged"])] for k, v in a["by_operator"].items()], [0.5, 0.25, 0.25])
    rep.note(L("These figures come from messages that people chose to check. They show what is reaching people who check. They are not the full size of fraud in Cameroon.",
               "Ces chiffres viennent de messages que des personnes ont choisi de vérifier. Ils montrent ce que reçoivent ces personnes, pas toute l'ampleur de la fraude au Cameroun."))
    return rep


def _change(L: "Words", now_n: int, before_n: int) -> str:
    if not before_n:
        return L("none the week before", "aucun la semaine précédente") if now_n else L("the same as the week before", "comme la semaine précédente")
    if now_n == before_n:
        return L(f"the same as the week before ({L.num(before_n)})", f"comme la semaine précédente ({L.num(before_n)})")
    up = now_n > before_n
    return L(f"{'up' if up else 'down'} from {L.num(before_n)} the week before", f"en {'hausse' if up else 'baisse'}, contre {L.num(before_n)} la semaine précédente")


_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|info|biz|xyz|top|site|online|buzz|club|shop|live|link|click|me|cm|io|co)\b(?:/\S*)?")


def defang(text: str) -> str:
    """A web address in a report is written so it cannot be opened by a click: hxxp and [.] (the usual practice in fraud and CERT
    reports). The reader still reads it exactly."""
    return _URL.sub(lambda m: m.group(0).replace("https://", "hxxps://").replace("http://", "hxxp://").replace(".", "[.]"), text or "")


def excerpt(text: str, limit: int = 220) -> str:
    """A short, clean extract of a message: whitespace tidied, links defanged, cut at the end of a sentence or a word, never mid-word."""
    t = " ".join((text or "").replace("\u25a0", " ").split())
    if len(t) > limit:
        cut = t[:limit]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        t = (cut[:end + 1] if end > limit * 0.5 else cut[:cut.rfind(" ")].rstrip(",;:")) + " …"
    return defang(t)


def weekly(org: str, operator: str = "", monday: str = "", lang: str = "en") -> ReportBuilder:
    """The week that ended on the Sunday before this Monday, for one organisation, laid out as fraud intelligence reports are: key
    findings, activity, fraud types, indicators, examples, recommended actions, a public advisory and the scope of the figures. Built from
    stored records only; nothing in it is written by a person or a model, so the same records always make the same report."""
    L = Words(lang)
    monday = monday or store.now()[:10]
    start, earlier, month = store.day_before(7, monday), store.day_before(14, monday), store.day_before(35, monday)
    a = store.analytics(operator=operator, since=start, until=monday)
    b = store.analytics(operator=operator, since=earlier, until=start)
    old = store.analytics(operator=operator, since=month, until=start)
    who = access.org_label(org)
    name = (who if operator == "other" else _operator_name(operator, lang)) if operator else L("All operators, Cameroon", "Tous les opérateurs, Cameroun")
    flagged, flagged_b = (sum(x["by_verdict"].get(v, 0) for v in ("scam", "suspicious")) for x in (a, b))
    d1, d2, total = L.day(start), L.day(store.day_before(1, monday)), a["total"]
    rep = ReportBuilder("weekly", L("Weekly fraud intelligence report", "Rapport hebdomadaire de renseignement sur la fraude"),
                        L(f"{d1} to {d2}. Coverage: {name}", f"Du {d1} au {d2}. Périmètre : {name}"), who, lang)
    seen_schemes = {x["key"] for x in old["top_schemes"]}
    seen_ind = {x["key"] for x in old["top_numbers"]} | {x["key"] for x in old["top_links"]}
    indicators = [(L("Phone number", "Numéro"), x["key"], x["n"]) for x in a["top_numbers"]] + [(L("Web address", "Adresse web"), defang(x["key"]), x["n"]) for x in a["top_links"]]
    new_ind = sum(1 for x in a["top_numbers"] + a["top_links"] if x["key"] not in seen_ind)
    status = lambda known: L("Recurring", "Récurrent") if known else L("New", "Nouveau")

    rep.heading(L("Key findings", "Points clés"))
    if not total:
        rep.bullets([L(f"No messages within this coverage were submitted between {d1} and {d2} ({L.num(b['total'])} the week before). No action is required.",
                       f"Aucun message de ce périmètre n'a été soumis du {d1} au {d2} ({L.num(b['total'])} la semaine précédente). Aucune action n'est requise.")])
    else:
        top = a["top_schemes"][0] if a["top_schemes"] else None
        rep.bullets([
            L(f"{L.num(total)} messages submitted for checking, {_change(L, total, b['total'])}. {L.num(flagged)} assessed as fraud or high risk, {_change(L, flagged, flagged_b)}.",
              f"{L.num(total)} messages soumis, {_change(L, total, b['total'])}. {L.num(flagged)} jugés frauduleux ou à haut risque, {_change(L, flagged, flagged_b)}."),
            (L(f"Most reported fraud type: {scheme_name(top['key'], lang).lower()} ({L.num(top['n'])}), {'new this week' if top['key'] not in seen_schemes else 'also seen in the previous four weeks'}.",
               f"Type de fraude le plus signalé : {scheme_name(top['key'], lang).lower()} ({L.num(top['n'])}), {'nouveau cette semaine' if top['key'] not in seen_schemes else 'déjà vu les quatre semaines précédentes'}.") if top else ""),
            (L(f"{L.num(len(indicators))} indicators (phone numbers and web addresses) reported, {L.num(new_ind)} of them new.",
               f"{L.num(len(indicators))} indicateurs (numéros et adresses web) signalés, dont {L.num(new_ind)} nouveaux.") if indicators else ""),
            (L(f"Amounts named in flagged messages: {L.fcfa(a['kept_fcfa'])}. This is what the messages mention, not money reported lost.",
               f"Montants cités dans les messages signalés : {L.fcfa(a['kept_fcfa'])}. C'est ce que mentionnent les messages, pas des pertes déclarées.") if a["kept_fcfa"] else "")])

    rep.heading(L("Activity", "Activité"))
    rep.tiles([(L("Messages submitted", "Messages soumis"), L.num(total)), (L("Fraud or high risk", "Fraude ou haut risque"), L.num(flagged)),
               (L("New indicators", "Nouveaux indicateurs"), L.num(new_ind))])

    rep.heading(L("Fraud types", "Types de fraude"))
    rep.table(L(["Fraud type", "Reports", "Status"], ["Type de fraude", "Signalements", "Statut"]),
              [[scheme_name(x["key"], lang), L.num(x["n"]), status(x["key"] in seen_schemes)] for x in a["top_schemes"]]
              + ([[L("Not yet classified", "Non encore classé"), L.num(a["unclassified"]), "-"]] if a.get("unclassified") else []), [0.55, 0.2, 0.25])

    rep.heading(L("Indicators", "Indicateurs"))
    rep.table(L(["Type", "Indicator", "Reports", "Status"], ["Type", "Indicateur", "Signalements", "Statut"]),
              [[kind, key, L.num(n), status((key.replace("[.]", ".")) in seen_ind)] for kind, key, n in indicators], [0.2, 0.45, 0.15, 0.2])

    examples, kinds = [], set()
    for r in a["flagged"]:
        if r["verdict"] == "scam" and (r.get("scheme") or "") not in kinds and len(examples) < 3:
            kinds.add(r.get("scheme") or "")
            examples.append([L.day(r["created"]), scheme_name(r["scheme"], lang) if r.get("scheme") else L("Not yet classified", "Non encore classé"), excerpt(r["masked_text"])])
    if examples:
        rep.heading(L("Representative messages", "Messages représentatifs"))
        rep.table(L(["Date", "Fraud type", "Extract (personal details removed)"], ["Date", "Type de fraude", "Extrait (données personnelles retirées)"]), examples, [0.2, 0.22, 0.58])

    rep.heading(L("Recommended actions", "Actions recommandées"))
    if not flagged:
        rep.bullets([L("No action is required this week.", "Aucune action n'est requise cette semaine.")])
    elif operator:
        rep.bullets([L("Check the listed phone numbers against your subscriber and mobile money records and apply your fraud procedures where they match.",
                       "Rapprochez les numéros listés de vos registres d'abonnés et de mobile money, et appliquez vos procédures anti-fraude en cas de correspondance.") if a["top_numbers"] else "",
                     L("Consider filtering the listed web addresses on your network, following your procedures.",
                       "Envisagez de filtrer les adresses web listées sur votre réseau, selon vos procédures.") if a["top_links"] else "",
                     L("Open any reference in the CheckAm workspace for its full case file.", "Ouvrez une référence dans l'espace CheckAm pour consulter son dossier complet.")])
    else:
        rep.bullets([L("Consider issuing the public advisory below through your channels.", "Envisagez de diffuser l'avis public ci-dessous par vos canaux.") if a["top_schemes"] else "",
                     L("Consider referring the listed web addresses to the national CIRT for takedown.",
                       "Envisagez de transmettre les adresses web listées au CIRT national pour leur fermeture.") if a["top_links"] else "",
                     L("Request the case file of any reference from CheckAm.", "Demandez à CheckAm le dossier de toute référence.")])

    kind = next((x["key"] for x in a["top_schemes"] if x["key"] in advice.SCHEMES), None)
    if kind:
        rep.heading(L("Public advisory (TLP:CLEAR, may be shared)", "Avis public (TLP:CLEAR, diffusable)"))
        for code, start_with in sorted((("en", "Beware of {}."), ("fr", "Attention : {}.")), key=lambda x: x[0] != lang):  # Cameroon reads both; the reader's first
            do, dont = advice.steps("scam", kind, {"text": "", "asks": [], "brands": [], "links": [], "numbers": []}, code, "", None)
            rep.text(" ".join([start_with.format(advice.label(kind, code))] + [x.rstrip(".") + "." for x in do[:2] + dont[:1]]))

    rep.heading(L("Scope and limits", "Périmètre et limites"))
    rep.note(L(f"Coverage: {name}. Source: messages that members of the public submitted to CheckAm from {d1} to {d2}, with the assessment CheckAm returned. "
               "The figures show what reaches people who check; they do not measure the total volume of fraud. Phone numbers appear only as CheckAm reference codes.",
               f"Périmètre : {name}. Source : messages soumis à CheckAm par le public du {d1} au {d2}, avec l'évaluation rendue par CheckAm. "
               "Ces chiffres montrent ce que reçoivent les personnes qui vérifient ; ils ne mesurent pas le volume total de la fraude. Les numéros n'apparaissent que sous forme de codes de référence CheckAm."))
    return rep
