from datetime import date
from decimal import Decimal

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter

from reisekosten import cli, render

try:
    render._chrome()
except render.RenderError:
    pytest.skip("chrome-headless-shell not installed", allow_module_level=True)

BERLIN = {"place": "Berlin", "country": "Deutschland"}


def test_pdf_with_cover_and_rotated_receipt(make, tmp_path):
    receipt = PdfWriter()
    receipt.add_blank_page(595, 842)
    receipt.add_blank_page(595, 842).rotate(90)
    receipt.write(str(tmp_path / "taxi.pdf"))
    report = make(
        "2026-03-02 08:00", [BERLIN], "2026-03-04 18:00", path=str(tmp_path / "t.yaml"),
        title='Größe & "Zweck" <b>', paid=10,
        costs=[{"kind": "transport", "label": "Taxi", "amount": 12.5, "file": "taxi.pdf"}],
    )
    cover = render.Eigenbeleg("Muster GmbH", "EIGEN-1", "Test Person", report.outstanding, "Anlage", date(2026, 3, 5))
    pages = PdfReader(str(render.write_pdf([report], tmp_path / "o.pdf", cover))).pages
    text = [p.extract_text() for p in pages]
    assert len(pages) == 4
    assert "58,50 €" in text[0]
    assert 'Größe & "Zweck" <b>' in text[1] and "68,50 €" in text[1]
    assert "Anhang #1 1/2" in text[2] and "Anhang #1 2/2" in text[3]


def test_images_are_read_or_refused(make, tmp_path):
    Image.new("RGB", (300, 500), "red").save(tmp_path / "ok.jpg")
    (tmp_path / "bad.jpg").write_bytes(b"not an image")

    def pdf(name):
        costs = [{"kind": "transport", "label": "Taxi", "amount": 5, "file": name}]
        report = make("2026-03-02 08:00", [BERLIN], "2026-03-04 18:00", path=str(tmp_path / "t.yaml"), costs=costs)
        return PdfReader(str(render.write_pdf([report], tmp_path / "o.pdf"))).pages

    assert len(pdf("ok.jpg")[1].images) == 1
    with pytest.raises(render.RenderError, match="bad.jpg"):
        pdf("bad.jpg")

    # Another format behind an image suffix never reaches its decoder.
    for fmt in ("EPS", "TIFF", "BMP"):
        Image.new("RGB", (30, 50), "red").save(tmp_path / "disguised.jpg", fmt)
        with pytest.raises(render.RenderError, match="disguised.jpg"):
            pdf("disguised.jpg")

    # Some phones save photos as MPO, a JPEG with a second picture.
    extra = [Image.new("RGB", (300, 500), "blue")]
    Image.new("RGB", (300, 500), "red").save(tmp_path / "phone.jpg", "MPO", save_all=True, append_images=extra)
    assert len(pdf("phone.jpg")[1].images) == 1


def test_money_format():
    assert render.euro(Decimal("1944")) == "1.944,00 €"
    assert render.euro(Decimal("-158.4")) == "-158,40 €"


def test_errors_are_one_line(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("title: x\n")
    assert cli.main(["check", str(bad)]) == 1
    assert "'stops' needs" in capsys.readouterr().err


def test_signs_only_with_the_signature_in_the_same_folder(tmp_path, capsys):
    text = (
        "title: Test\ntraveler: Test Person\npurpose: Meeting\nstops:\n"
        "  - {place: Ulm, country: Deutschland, at: 2026-03-02 08:00}\n"
        "  - {place: Berlin, country: Deutschland}\n"
        "  - {place: Ulm, country: Deutschland, at: 2026-03-04 18:00}\n"
    )
    files = {}
    for name in ("anna", "ben"):
        files[name] = tmp_path / name / "trips" / "2026" / "berlin.yaml"
        files[name].parent.mkdir(parents=True)
        files[name].write_text(text)
    Image.new("RGBA", (300, 100), "black").save(tmp_path / "anna/signature.png")

    def pdf(name, *options):
        assert cli.main(["pdf", str(files[name]), "--date", "2026-03-05", *options]) == 0
        return PdfReader(str(tmp_path / name / "out" / "2026-03-02-Test.pdf")).pages[0]

    plain, signed = pdf("anna"), pdf("anna", "--sign")
    assert not plain.images and "Ort, Datum und Unterschrift" in plain.extract_text()
    assert len(signed.images) == 1 and "05.03.2026" in signed.extract_text()
    # Two people on the same days: neither the check nor the signature crosses folders.
    assert "also claimed" not in capsys.readouterr().out
    assert cli.main(["pdf", str(files["ben"]), "--sign"]) == 1
    assert "ben/signature.png" in capsys.readouterr().err
    assert cli.main(["pdf", *map(str, files.values()), "--sign", "--eigenbeleg", "E-1", "--company", "X"]) == 1
    assert "different folders" in capsys.readouterr().err
    assert cli.main(["pdf", str(files["anna"]), "--eigenbeleg", "E-1"]) == 1
    assert "--company" in capsys.readouterr().err
