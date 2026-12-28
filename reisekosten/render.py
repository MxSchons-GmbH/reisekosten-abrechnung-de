"""Report as HTML and PDF, with receipts and an optional Eigenbeleg cover."""

from __future__ import annotations

import base64
import io
import os
import re
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from html import escape
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter, Transformation

from .calc import Report
from .trip import Cost

ASSETS = Path(__file__).parent / "assets"
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
# Receipts come from mail. Without this list Pillow picks the decoder by content (EPS runs Ghostscript).
IMAGE_FORMATS = ("PNG", "JPEG", "WEBP", "GIF")
MEAL_NAMES = {"breakfast": "Frühstück", "lunch": "Mittagessen", "dinner": "Abendessen"}
COST_SECTIONS = (
    ("lodging", "ÜBERNACHTUNGSKOSTEN"),
    ("transport", "FAHRTKOSTEN"),
    ("other", "REISENEBENKOSTEN"),
)


class RenderError(RuntimeError):
    pass


def euro(amount: Decimal) -> str:
    text = f"{amount:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{text} €"


def _duration(report: Report) -> str:
    seconds = int((report.trip.end - report.trip.start).total_seconds())
    parts = [(seconds // 86400, "Tag", "Tage"), (seconds // 3600 % 24, "Stunde", "Stunden"),
             (seconds // 60 % 60, "Minute", "Minuten")]
    return ", ".join(f"{n} {one if n == 1 else many}" for n, one, many in parts if n)


def _row(label: str, text: str = "", amount: str = "") -> str:
    return f"<tr><th>{escape(label)}</th><td>{text}</td><td class=num>{amount}</td></tr>"


def _section(title: str, rows: list[str]) -> str:
    return f"<section><h2>{title}</h2><table>{''.join(rows)}</table></section>" if rows else ""


def _itinerary(report: Report) -> list[str]:
    trip = report.trip
    middle = "Etappe" if len(trip.stops) > 3 else "Reiseziel"
    entries = []
    for i, stop in enumerate(trip.stops):
        label = "Reisebeginn" if i == 0 else "Reiseende" if i == len(trip.stops) - 1 else middle
        when = f"{stop.at:%d.%m.%Y, %H:%M}" if stop.timed else "-"
        entries.append((stop.at, 1, _row(label, escape(stop.place), when)))
    for b in trip.breaks:
        days = f"Unterbrechung {b.days} {'Tag' if b.days == 1 else 'Tage'}"
        span = f"{b.first:%d.%m.%Y}" + (f" - {b.last:%d.%m.%Y}" if b.days > 1 else "")
        entries.append((datetime.combine(b.first, datetime.min.time()), 0, _row(days, "privat", span)))
    end = entries.pop(len(trip.stops) - 1)
    return [row for *_, row in sorted(entries, key=lambda e: e[:2])] + [end[2]]


def _allowances(report: Report) -> list[str]:
    names = {"first": "Erster Tag", "last": "Letzter Tag", "day_trip": "Eintägige Reise"}
    rows = []
    for a in report.allowances:
        if a.role == "between":
            name = "Zwischentag" if a.count == 1 else "Zwischentage"
            text = f"{a.count} x Tagespauschale {a.label}"
        else:
            name = names[a.role]
            kind = "Tagespauschale" if a.full else "Pauschale über 8 Stunden" if a.role == "day_trip" else "An-/Abreise-Pauschale"
            text = f"{kind} {a.label}" if a.amount else "bis 8 Stunden: keine Pauschale"
        rows.append(_row(name, escape(text), euro(a.amount)))
    for day in report.trip.skip_days:
        rows.append(_row("Ohne Ansatz", f"{day:%d.%m.%Y}, in anderer Reisekostenabrechnung erfasst", euro(Decimal(0))))
    return rows


def _meals(report: Report) -> list[str]:
    return [
        _row(m.label, ", ".join(f"{n} x {MEAL_NAMES[k]}" for k, n in m.counts.items()), euro(-m.amount))
        for m in report.meal_lines
    ]


def _costs(report: Report, kind: str, numbers: dict[int, int]) -> list[str]:
    rows = []
    for i, c in enumerate(report.trip.costs):
        if c.kind != kind:
            continue
        notes = [f"{c.on:%d.%m.%Y}" if c.on else "", f"Anhang #{numbers[i]}" if i in numbers else ""]
        text = "<br>".join([escape(c.label), *filter(None, notes)])
        amount = euro(c.amount) + (f"<br><span class=soft>{escape(c.original)}</span>" if c.original else "")
        rows.append(_row(c.title, text, amount))
    return rows


def _attachment_numbers(report: Report) -> dict[int, int]:
    with_file = [i for i, c in enumerate(report.trip.costs) if c.file]
    # Numbered in the order they appear on the page.
    order = {kind: n for n, (kind, _) in enumerate(COST_SECTIONS)}
    with_file.sort(key=lambda i: order[report.trip.costs[i].kind])
    return {i: n for n, i in enumerate(with_file, 1)}


def _page(body: str, title: str) -> str:
    css = (ASSETS / "style.css").read_text(encoding="utf-8")
    css_title = "".join(c if c.isalnum() or c == " " else f"\\{ord(c):06x}" for c in title)
    css = css.replace("%TITLE%", css_title)
    return (
        f"<!doctype html><html lang=de><meta charset=utf-8><title>{escape(title)}</title>"
        f"<style>{css}</style><body>{body}</body></html>"
    )


def _sign(signature: Signature | None) -> str:
    if not signature:
        return "<div class=sign>Ort, Datum und Unterschrift</div>"
    try:
        with Image.open(signature.image, formats=("PNG", "JPEG")) as image:
            image.load()
            kind = image.get_format_mimetype()
    except (UnidentifiedImageError, OSError) as e:
        raise RenderError(f"Cannot read the signature {signature.image.name}: {e}") from None
    data = base64.b64encode(signature.image.read_bytes()).decode()
    return (
        f"<div class=signed><span>{signature.on:%d.%m.%Y}</span><img src='data:{kind};base64,{data}' alt=''></div>"
        "<div class='sign after'>Datum und Unterschrift</div>"
    )


def report_html(report: Report, signature: Signature | None = None) -> str:
    trip = report.trip
    numbers = _attachment_numbers(report)
    head = [("Reisetitel", trip.title), ("Reisende Person", trip.traveler), ("Projekt", trip.project),
            ("Kommentar", trip.purpose), ("Reisedauer", _duration(report))]
    sources = Counter(d.rate.year for d in report.days)
    years = " und ".join(map(str, sorted(sources)))
    body = [
        "<h1>REISEKOSTENABRECHNUNG</h1>",
        "<section class=head><table>", *(_row(k, escape(v)) for k, v in head if v), "</table></section>",
        _section("REISEVERLAUF", _itinerary(report)),
        _section("VERPFLEGUNGSMEHRAUFWAND", _allowances(report)),
        _section("ABZUG FÜR MAHLZEITEN", _meals(report)).replace("<section>", "<section class=meals>"),
        *(_section(title, _costs(report, kind, numbers)) for kind, title in COST_SECTIONS),
        "<div class=closing><table class=totals>",
        f"<tr class=total><td>Gesamtsumme</td><td>{euro(report.total)}</td></tr>",
        f"<tr><td>Ausgezahlt</td><td>{euro(trip.paid)}</td></tr>",
        f"<tr><td>Ausstehende Zahlungen</td><td>{euro(report.outstanding)}</td></tr></table></div>",
        f"<div class=closing>{_sign(signature)}",
        f"<p class=basis>Pauschalen nach § 9 Abs. 4a EStG und BMF-Übersicht {years}.</p></div>",
    ]
    return _page("".join(body), trip.title)


@dataclass(frozen=True)
class Signature:
    image: Path
    on: date


@dataclass(frozen=True)
class Eigenbeleg:
    company: str
    number: str
    payee: str
    amount: Decimal
    reason: str
    on: date


def eigenbeleg_html(e: Eigenbeleg, signature: Signature | None = None) -> str:
    rows = [("Belegnummer", e.number), ("Betrag", euro(e.amount)), ("Empfänger", e.payee),
            ("Verwendungszweck", "Reisekostenabrechnung"), ("Grund für Eigenbeleg", e.reason),
            ("Datum", f"{e.on:%d.%m.%Y}")]
    table = "".join(_row(k, escape(v)) for k, v in rows)
    body = (
        f"<h1>Eigenbeleg {escape(e.company)}</h1><section class='head cover'><table>{table}</table></section>"
        f"{_sign(signature)}"
    )
    return _page(body, f"Eigenbeleg {e.number}")


def _chrome() -> Path:
    if os.environ.get("REISEKOSTEN_CHROME"):
        return Path(os.environ["REISEKOSTEN_CHROME"])
    # Not Google Chrome.app: its headless runs hang and block the real browser.
    cache = Path.home() / "Library/Caches/ms-playwright"
    found = sorted(
        cache.glob("chromium_headless_shell-*/*/chrome-headless-shell"),
        key=lambda p: int(re.search(r"shell-(\d+)", str(p))[1]),
    )
    if not found:
        raise RenderError("chrome-headless-shell not found. Install it: npx playwright install chromium-headless-shell")
    return found[-1]


def html_to_pdf(html: str) -> bytes:
    with tempfile.TemporaryDirectory(prefix="reisekosten-") as tmp:
        page, out = Path(tmp) / "page.html", Path(tmp) / "out.pdf"
        page.write_text(html, encoding="utf-8")
        result = subprocess.run(
            [str(_chrome()), "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp}/profile",
             "--no-pdf-header-footer", f"--print-to-pdf={out}", page.as_uri()],
            capture_output=True, text=True, timeout=60,
        )
        if not out.exists():
            raise RenderError(f"Chrome made no PDF: {result.stderr[-500:]}")
        return out.read_bytes()


def _receipt_pages(cost: Cost, number: int) -> PdfWriter:
    """Each receipt page, scaled to fit below a header line."""
    file = cost.file
    if file.suffix.lower() in IMAGE_TYPES:
        try:
            with Image.open(file, formats=IMAGE_FORMATS) as image:
                buffer = io.BytesIO()
                ImageOps.exif_transpose(image).convert("RGB").save(buffer, "PDF", resolution=150, quality=90)
        except (UnidentifiedImageError, OSError) as e:
            raise RenderError(f"Cannot read the image {file.name}: {e}. Export it as JPG, PNG or PDF.") from None
        pages = PdfWriter(clone_from=buffer).pages
    elif file.suffix.lower() == ".pdf":
        reader = PdfReader(str(file))
        if reader.is_encrypted and not reader.decrypt(""):
            raise RenderError(f"Receipt is password protected: {file.name}")
        pages = PdfWriter(clone_from=reader).pages
    else:
        raise RenderError(f"Receipt must be a PDF or an image: {file.name}")

    when = f" {cost.on:%d.%m.%Y}" if cost.on else ""
    headers = "".join(
        f"<div class=attachment><h3>{escape(cost.title)} - {escape(cost.label)}</h3>"
        f"<p>Anhang #{number} {i}/{len(pages)}{when}</p></div>"
        for i in range(1, len(pages) + 1)
    )
    writer = PdfWriter(clone_from=io.BytesIO(html_to_pdf(_page(headers, cost.label))))
    for target, page in zip(writer.pages, pages, strict=True):
        page.transfer_rotation_to_content()
        box, width, height = page.cropbox, float(target.mediabox.width), float(target.mediabox.height)
        left, bottom, room_w, room_h = 48, 40, width - 96, height - 160
        scale = min(room_w / float(box.width), room_h / float(box.height))
        x = left + (room_w - float(box.width) * scale) / 2 - float(box.left) * scale
        y = bottom + room_h - float(box.top) * scale
        target.merge_transformed_page(page, Transformation().scale(scale).translate(x, y))
    return writer


def write_pdf(
    reports: list[Report], out: Path, cover: Eigenbeleg | None = None, signature: Signature | None = None
) -> Path:
    writer = PdfWriter()
    if cover:
        writer.append(io.BytesIO(html_to_pdf(eigenbeleg_html(cover, signature))))
    for report in reports:
        writer.append(io.BytesIO(html_to_pdf(report_html(report, signature))))
        for i, number in _attachment_numbers(report).items():
            buffer = io.BytesIO()
            _receipt_pages(report.trip.costs[i], number).write(buffer)
            buffer.seek(0)
            writer.append(buffer)
    title = f"Eigenbeleg {cover.number}" if cover else reports[0].trip.title
    writer.add_metadata({"/Title": title})
    out.parent.mkdir(parents=True, exist_ok=True)
    writer.write(str(out))
    return out
