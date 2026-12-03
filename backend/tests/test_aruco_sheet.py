import re
from dataclasses import replace

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from scanit import aruco, aruco_sheet
from scanit.app import create_app
from scanit.config import Settings

PT_PER_M = aruco_sheet.POINTS_PER_M


@pytest.fixture
def settings(tmp_path):
    return replace(Settings(), data_dir=tmp_path)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings), raise_server_exceptions=False)


def pages(pdf: bytes) -> list[str]:
    return [m.decode("latin-1") for m in re.findall(rb"stream\n(.*?)endstream", pdf, re.S)]


def block(content: str, name: str) -> str:
    return content.split(f"%scanit-{name}-begin")[1].split(f"%scanit-{name}-end")[0]


def rasterize_marker(content: str, px_per_pt: float = 4.0):
    """Dibuja los rectángulos del marcador tal como están en el PDF, con margen blanco."""
    rects = [tuple(map(float, m)) for m in re.findall(r"([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re", block(content, "marker"))]
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects)
    y1 = max(r[1] + r[3] for r in rects)
    pad = (x1 - x0) / 3
    w, h = int((x1 - x0 + 2 * pad) * px_per_pt), int((y1 - y0 + 2 * pad) * px_per_pt)
    image = np.full((h, w), 255, np.uint8)
    for x, y, rw, rh in rects:
        left = int(round((x - x0 + pad) * px_per_pt))
        right = int(round((x + rw - x0 + pad) * px_per_pt))
        top = h - int(round((y + rh - y0 + pad) * px_per_pt))     # PDF: y hacia arriba
        bottom = h - int(round((y - y0 + pad) * px_per_pt))
        image[top:bottom, left:right] = 0
    return image, (x1 - x0, y1 - y0)


def test_sheet_has_one_detectable_marker_per_page_at_exact_size(settings):
    request = aruco_sheet.SheetRequest.from_settings(settings, 0.10, "letter")
    pdf = aruco_sheet.build_sheet(request, settings)
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    contents = pages(pdf)
    assert len(contents) == 2
    detector = aruco.make_detector("DICT_4X4_50")
    for marker_id, content in zip((0, 1), contents):
        image, (width_pt, height_pt) = rasterize_marker(content)
        # El cuadrado negro exterior mide exactamente el lado pedido.
        assert width_pt == pytest.approx(0.10 * PT_PER_M, abs=0.01)
        assert height_pt == pytest.approx(0.10 * PT_PER_M, abs=0.01)
        _, ids, _ = detector.detectMarkers(image)
        assert ids is not None and ids.ravel().tolist() == [marker_id]


def test_control_ruler_is_ten_centimeters(settings):
    content = pages(aruco_sheet.build_sheet(aruco_sheet.SheetRequest.from_settings(settings), settings))[0]
    xs = [float(x) for x in re.findall(r"([\d.]+) [\d.]+ m", block(content, "ruler"))]
    assert max(xs) - min(xs) == pytest.approx(0.10 * PT_PER_M, abs=0.01)


def test_paper_sizes_and_xref_offsets(settings):
    for paper, (w, h) in aruco_sheet.PAPER_SIZES_M.items():
        pdf = aruco_sheet.build_sheet(aruco_sheet.SheetRequest.from_settings(settings, 0.12, paper), settings)
        assert f"/MediaBox [0 0 {w * PT_PER_M:.3f} {h * PT_PER_M:.3f}]".encode() in pdf
        start = int(pdf.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
        entries = pdf[start:].split(b"trailer")[0].splitlines()[3:]
        for number, entry in enumerate(entries, start=1):
            offset = int(entry[:10])
            assert pdf[offset:].startswith(b"%d 0 obj" % number)


def test_marker_must_fit_paper(settings):
    largest = aruco_sheet.max_marker_side_m("letter", settings.sheet_margin_m)
    assert 0.12 < largest < 0.20
    with pytest.raises(aruco_sheet.SheetError) as exc:
        aruco_sheet.build_sheet(aruco_sheet.SheetRequest.from_settings(settings, largest + 0.005, "letter"), settings)
    assert exc.value.error_code == "MARKER_TOO_LARGE_FOR_PAPER"


def test_endpoint_returns_pdf(client):
    r = client.get("/calibration-board/sheet.pdf", params={"marker_side_m": 0.12, "paper": "a4"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert "12_0cm-a4.pdf" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    assert r.content.startswith(b"%PDF")


def test_endpoint_defaults_to_settings(client):
    r = client.get("/calibration-board/sheet.pdf")
    assert r.status_code == 200 and "10_0cm-letter.pdf" in r.headers["content-disposition"]


@pytest.mark.parametrize("params, code", [
    ({"marker_side_m": 0.01}, "MARKER_SIDE_OUT_OF_RANGE"),
    ({"marker_side_m": 0.45}, "MARKER_TOO_LARGE_FOR_PAPER"),
    ({"marker_side_m": -1}, "INVALID_REQUEST"),
    ({"paper": "legal"}, "INVALID_REQUEST"),
])
def test_endpoint_rejects_invalid_parameters(client, params, code):
    r = client.get("/calibration-board/sheet.pdf", params=params)
    assert r.status_code == 400 and r.json()["error_code"] == code
