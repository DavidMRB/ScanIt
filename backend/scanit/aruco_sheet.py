"""Hoja imprimible de la ScanIt Calibration Board: un marcador ArUco por página.

El PDF es vectorial y se escribe a mano (sin dependencias nuevas): el cuadrado
negro exterior del marcador mide exactamente `marker_side_m` al imprimir al
100 %. Cada página lleva:

* el marcador con una zona blanca de una celda alrededor (la necesita la
  detección);
* marcas de centro fuera de esa zona blanca, para medir con cinta la distancia
  entre los centros de los dos marcadores (`marker_separation_m`);
* una regla de control de 10 cm para comprobar que no se escaló al imprimir.

Los bits de cada marcador salen de `cv2.aruco.generateImageMarker`, el mismo
diccionario con el que detecta `aruco.py`.

Coordenadas: PDF usa puntos (1/72 in) con el origen abajo a la izquierda; la
fila 0 de la matriz de celdas de OpenCV es la de arriba.

Uso desde la línea de comandos (genera el PDF en el PC):
`python -m scanit.aruco_sheet --marker-side-cm 10 --paper letter -o hoja-aruco.pdf`
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import aruco
from .config import Settings

POINTS_PER_M = 72 / 0.0254
PAPER_SIZES_M = {"letter": (0.2159, 0.2794), "a4": (0.210, 0.297)}
PAPER_LABELS = {"letter": "carta", "a4": "A4"}
CONTROL_RULER_M = 0.10
# Separación entre la zona blanca y las marcas de centro, y largo de cada marca.
_TICK_GAP_M = 0.002
_TICK_LENGTH_M = 0.006
# Alturas reservadas (puntos) para el encabezado y para la regla y las instrucciones.
_HEADER_PT = 36.0
_FOOTER_PT = 104.0
_BLOCK_GAP_M = 0.006


class SheetError(Exception):
    def __init__(self, error_code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.details = details


@dataclass(frozen=True)
class SheetRequest:
    board_id: str
    dictionary: str
    marker_ids: tuple[int, ...]
    marker_side_m: float
    paper: str
    margin_m: float

    @classmethod
    def from_settings(cls, settings: Settings, marker_side_m: float | None = None,
                      paper: str | None = None) -> "SheetRequest":
        return cls(settings.calibration_board_id, settings.calibration_board_dictionary,
                   tuple(settings.calibration_board_marker_ids),
                   settings.sheet_default_marker_side_m if marker_side_m is None else marker_side_m,
                   settings.sheet_default_paper if paper is None else paper, settings.sheet_margin_m)


def marker_cells(dictionary: str, marker_id: int) -> np.ndarray:
    """Matriz booleana (True = negro) del marcador con su borde negro de una celda;
    para DICT_4X4_50 es 6x6. La fila 0 es la de arriba."""
    d = aruco.get_dictionary(dictionary)
    if not 0 <= marker_id < d.bytesList.shape[0]:
        raise SheetError("INVALID_MARKER_ID", f"El marcador {marker_id} no existe en {dictionary}.")
    size = d.markerSize + 2
    return cv2.aruco.generateImageMarker(d, marker_id, size, borderBits=1) < 128


def _page_size_pt(paper: str) -> tuple[float, float]:
    if paper not in PAPER_SIZES_M:
        raise SheetError("UNSUPPORTED_PAPER", f"Papel no admitido: {paper}.", {"allowed": sorted(PAPER_SIZES_M)})
    w, h = PAPER_SIZES_M[paper]
    return w * POINTS_PER_M, h * POINTS_PER_M


def _marker_box_pt(paper: str, margin_m: float) -> tuple[float, float, float, float]:
    """Caja (x, y, ancho, alto) disponible para el marcador, su zona blanca y sus marcas."""
    w, h = _page_size_pt(paper)
    margin, gap = margin_m * POINTS_PER_M, _BLOCK_GAP_M * POINTS_PER_M
    bottom = margin + _FOOTER_PT + gap
    top = h - margin - _HEADER_PT - gap
    return margin, bottom, w - 2 * margin, top - bottom


def max_marker_side_m(paper: str, margin_m: float, cells: int = 6) -> float:
    """Mayor lado de marcador que cabe en la página con su zona blanca (una celda por
    lado) y sus marcas de centro."""
    _, _, bw, bh = _marker_box_pt(paper, margin_m)
    ticks = 2 * (_TICK_GAP_M + _TICK_LENGTH_M) * POINTS_PER_M
    return (min(bw, bh) - ticks) / (1 + 2 / cells) / POINTS_PER_M


def _text(value: str) -> str:
    """Cadena literal PDF en WinAnsiEncoding (cubre los acentos del español)."""
    try:
        raw = value.encode("cp1252")
    except UnicodeEncodeError as exc:
        raise ValueError(f"Texto no representable en la hoja: {value!r}") from exc
    escaped = raw.decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"({escaped})"


def _cm(meters: float) -> str:
    return f"{meters * 100:.1f}".replace(".", ",")


def _f(value: float) -> str:
    return f"{value:.3f}"


def _page_content(request: SheetRequest, marker_id: int, index: int) -> str:
    w, h = _page_size_pt(request.paper)
    margin = request.margin_m * POINTS_PER_M
    cells = marker_cells(request.dictionary, marker_id)
    n = cells.shape[0]
    side = request.marker_side_m * POINTS_PER_M
    cell = side / n
    quiet = cell
    bx, by, bw, bh = _marker_box_pt(request.paper, request.margin_m)
    cx, cy = bx + bw / 2, by + bh / 2
    x0, y0 = cx - side / 2, cy - side / 2

    out: list[str] = []
    # Encabezado.
    out += ["BT", f"/F2 15 Tf {_f(margin)} {_f(h - margin - 15)} Td",
            _text(f"ScanIt · Marcador ArUco ID {marker_id}") + " Tj", "ET"]
    subtitle = (f"Board {request.board_id} · {request.dictionary} · hoja {index + 1} de "
                f"{len(request.marker_ids)} · lado: {_cm(request.marker_side_m)} cm · "
                f"papel {PAPER_LABELS[request.paper]}")
    out += ["BT", f"/F1 9 Tf {_f(margin)} {_f(h - margin - 31)} Td", _text(subtitle) + " Tj", "ET"]

    # Marcador: todas las celdas negras en un único trazado, rellenado de una vez (sin
    # juntas entre rectángulos). Las filas contiguas se agrupan en un solo rectángulo.
    out += ["%scanit-marker-begin", "0 g"]
    for r in range(n):
        c = 0
        while c < n:
            if not cells[r, c]:
                c += 1
                continue
            start = c
            while c < n and cells[r, c]:
                c += 1
            out.append(f"{_f(x0 + start * cell)} {_f(y0 + (n - 1 - r) * cell)} {_f((c - start) * cell)} {_f(cell)} re")
    out += ["f", "%scanit-marker-end"]

    # Marcas de centro, fuera de la zona blanca.
    gap, tick = _TICK_GAP_M * POINTS_PER_M, _TICK_LENGTH_M * POINTS_PER_M
    near = side / 2 + quiet + gap
    out += ["0.6 w 0 G"]
    out += [f"{_f(cx - near - tick)} {_f(cy)} m {_f(cx - near)} {_f(cy)} l S",
            f"{_f(cx + near)} {_f(cy)} m {_f(cx + near + tick)} {_f(cy)} l S",
            f"{_f(cx)} {_f(cy - near - tick)} m {_f(cx)} {_f(cy - near)} l S",
            f"{_f(cx)} {_f(cy + near)} m {_f(cx)} {_f(cy + near + tick)} l S"]

    # Regla de control de 10 cm, con marcas cada centímetro.
    ruler = CONTROL_RULER_M * POINTS_PER_M
    ry = margin + 84
    out += ["%scanit-ruler-begin", "0.8 w", f"{_f(margin)} {_f(ry)} m {_f(margin + ruler)} {_f(ry)} l S"]
    for i in range(11):
        x = margin + i * ruler / 10
        out.append(f"{_f(x)} {_f(ry)} m {_f(x)} {_f(ry + (8 if i in (0, 5, 10) else 5))} l S")
    out.append("%scanit-ruler-end")
    for i in (0, 5, 10):
        out += ["BT", f"/F1 7 Tf {_f(margin + i * ruler / 10 - 2)} {_f(ry + 11)} Td", _text(str(i)) + " Tj", "ET"]
    out += ["BT", f"/F1 8 Tf {_f(margin)} {_f(ry - 14)} Td",
            _text("Regla de control (cm): debe medir exactamente 10 cm. Si no, la hoja no se imprimió al 100 %.")
            + " Tj", "ET"]

    instructions = [
        "1. Imprime al 100 % («Tamaño real»); desactiva «Ajustar a la página». No reduzcas ni amplíes.",
        "2. Mide con regla el lado real del cuadrado negro y registra esa medida en la app (en cm).",
        "3. Pega la hoja plana, sin arrugas ni brillos, en una pared o en el suelo; no la muevas durante el escaneo.",
        "4. Separa los marcadores (p. ej. 1 m) y mide la distancia entre sus centros con las marcas de centro.",
        "5. Deja libre el margen blanco alrededor del cuadrado negro: no lo tapes ni lo recortes.",
    ]
    for i, line in enumerate(instructions):
        out += ["BT", f"/F1 9 Tf {_f(margin)} {_f(margin + 48 - i * 12)} Td", _text(line) + " Tj", "ET"]
    return "\n".join(out) + "\n"


def _pdf(contents: list[str], width: float, height: float, title: str) -> bytes:
    objects: list[bytes] = []
    page_ids = [6 + 2 * i for i in range(len(contents))]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{' '.join(f'{i} 0 R' for i in page_ids)}] "
                   f"/Count {len(contents)} >>".encode())
    for base in ("Helvetica", "Helvetica-Bold"):
        objects.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding >>".encode())
    objects.append(f"<< /Title {_text(title)} /Producer (ScanIt) >>".encode("latin-1"))
    for i, content in enumerate(contents):
        stream = content.encode("latin-1")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_f(width)} {_f(height)}] "
                       f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {page_ids[i] + 1} 0 R >>".encode())
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream")

    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(data))
        data += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    data += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    data += b"trailer\n<< /Size %d /Root 1 0 R /Info 5 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(data)


def build_sheet(request: SheetRequest, settings: Settings) -> bytes:
    """PDF con un marcador por página. Errores explícitos si el lado está fuera del
    rango admitido o no cabe en el papel."""
    side = request.marker_side_m
    if not settings.min_marker_side_m <= side <= settings.max_marker_side_m:
        raise SheetError("MARKER_SIDE_OUT_OF_RANGE", "Lado del marcador fuera de rango.",
                         {"min_m": settings.min_marker_side_m, "max_m": settings.max_marker_side_m})
    width, height = _page_size_pt(request.paper)
    cells = marker_cells(request.dictionary, request.marker_ids[0]).shape[0]
    largest = max_marker_side_m(request.paper, request.margin_m, cells)
    if side > largest:
        raise SheetError("MARKER_TOO_LARGE_FOR_PAPER",
                         f"Un marcador de {_cm(side)} cm no cabe en papel {PAPER_LABELS[request.paper]}.",
                         {"max_marker_side_m": round(largest, 4), "paper": request.paper})
    contents = [_page_content(request, marker_id, i) for i, marker_id in enumerate(request.marker_ids)]
    return _pdf(contents, width, height, f"ScanIt {request.board_id} - marcadores ArUco")


def sheet_filename(request: SheetRequest) -> str:
    ids = "-".join(str(i) for i in request.marker_ids)
    return f"scanit-aruco-{request.board_id}-ids-{ids}-{_cm(request.marker_side_m).replace(',', '_')}cm-{request.paper}.pdf"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genera la hoja imprimible de la ScanIt Calibration Board.")
    settings = Settings.from_env()
    parser.add_argument("--marker-side-cm", type=float, default=settings.sheet_default_marker_side_m * 100,
                        help="Lado del cuadrado negro del marcador, en cm.")
    parser.add_argument("--paper", choices=sorted(PAPER_SIZES_M), default=settings.sheet_default_paper)
    parser.add_argument("-o", "--output", type=Path, help="Archivo PDF de salida.")
    args = parser.parse_args(argv)
    request = SheetRequest.from_settings(settings, args.marker_side_cm / 100, args.paper)
    try:
        pdf = build_sheet(request, settings)
    except SheetError as exc:
        parser.error(f"{exc.error_code}: {exc.message} {exc.details or ''}")
    output = args.output or Path(sheet_filename(request))
    output.write_bytes(pdf)
    print(f"Hoja escrita en {output} ({len(request.marker_ids)} páginas, lado {_cm(request.marker_side_m)} cm)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
