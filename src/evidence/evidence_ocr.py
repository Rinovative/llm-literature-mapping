"""Page texts of a PDF without a text layer, recognised by OCR (RapidOCR) on the rendered page images, and the page images agents read.

Responsibilities:
  - Render every page of the PDF bytes with pypdfium2 at 300 dpi and recognise its text lines with one RapidOCR engine
    for the whole document (`recognize_pages`)
  - Render the first pages of the PDF bytes as the PNG images of the render profile `RENDER` (`render_pngs`), which the
    review's image readers read; one renderer (`_render`) serves both
  - Put the recognised lines of a page in reading order (`_ordered`): a full-width line is its own band, and between two
    of them the lines of the left column come before those of the right one
  - Name the extraction in `EXTRACTOR`: the format version and the versions of rapidocr, onnxruntime and pypdfium2

Design principles:
  - rapidocr, onnxruntime and cv2 are imported only where the engine is built (`_engine`), so every reader of the
    page-text cache that imports this package, the identification on the login node included, never loads onnxruntime
  - Bounded threads: onnxruntime runs `threads` intra-op threads and one inter-op thread, OpenCV `threads`
  - Documents, pages and bitmaps are closed on every path

This module does NOT:
  - Read or write the page-text cache, take the per-PDF lock or decide when recognised text replaces a text layer
    (evidence_text owns that)

Notes:
  Format version `ocr/1` of `EXTRACTOR`:
    300 dpi rendering, RapidOCR defaults otherwise (detection, orientation classification and recognition with its
    default text score), the reading order of `_ordered`, the lines of a page joined with a newline. Bump it when any of
    these changes.
  Render profile `png/1` of `RENDER`: whole pages at 180 dpi, scaled down so the long edge is at most 2400 pixels as
  PDFium rounds it (`_png_scale`), on white, the page's own rotation applied, RGB PNG encoded by Pillow; with the
  versions of pypdfium2 and Pillow.

"""

import bisect
import io
import math
from collections.abc import Callable, Sequence
from importlib import metadata
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker

EXTRACTOR = f"ocr/1 rapidocr/{metadata.version('rapidocr')} onnxruntime/{metadata.version('onnxruntime')} pypdfium2/{metadata.version('pypdfium2')}"
_SCALE = 300 / 72  # 300 dpi; PDF user space has 72 points per inch
_PNG_DPI, _PNG_EDGE = 180, 2400  # the page images of `render_pngs`: 180 dpi, the long edge at most 2400 pixels
RENDER = f"png/1 {_PNG_DPI}dpi edge{_PNG_EDGE} rgb pypdfium2/{metadata.version('pypdfium2')} pillow/{metadata.version('pillow')}"

type _Box = tuple[float, float, float, float]  # x0, y0 (top), x1, y1 in pixels of the rendered page
type _Line = tuple[_Box, str]


def _engine(threads: int) -> Callable[[Any], list[_Line]]:
    """Build one RapidOCR engine with bounded threads; the callable returns the recognised lines of an image with their boxes."""
    import cv2  # noqa: PLC0415 - heavy, loaded only where OCR runs (module docstring)
    from rapidocr import RapidOCR  # noqa: PLC0415 - loads onnxruntime, only where OCR runs (module docstring)

    cv2.setNumThreads(threads)
    engine = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": threads, "EngineConfig.onnxruntime.inter_op_num_threads": 1})

    def recognise(image: Any) -> list[_Line]:  # noqa: ANN401 - the BGR ndarray of an untyped pypdfium2 bitmap
        result: Any = engine(image)
        boxes, texts = getattr(result, "boxes", None), getattr(result, "txts", None)
        if boxes is None or texts is None:  # an empty RapidOCROutput, or a detection without recognised text
            return []
        lines: list[_Line] = []
        for box, line in zip(boxes, texts, strict=True):
            xs, ys = [float(point[0]) for point in box], [float(point[1]) for point in box]
            lines.append(((min(xs), min(ys), max(xs), max(ys)), str(line)))
        return lines

    return recognise


def _ordered(lines: Sequence[_Line], width: float) -> list[str]:
    """Return the texts in reading order: spanning lines as bands by their top, the other lines left column before right per band."""
    centre = width / 2
    spanning = sorted((line for line in lines if line[0][0] < centre < line[0][2]), key=lambda line: line[0][1])
    tops = [box[1] for box, _ in spanning]
    bands: list[tuple[list[str], list[str]]] = [([], []) for _ in range(len(spanning) + 1)]  # band k lies above spanning line k
    for (x0, y0, x1, _), line in lines:
        if not x0 < centre < x1:
            bands[bisect.bisect_right(tops, y0)][0 if x1 <= centre else 1].append(line)
    ordered: list[str] = []
    for index, (left, right) in enumerate(bands):
        ordered.extend(left + right)
        if index < len(spanning):
            ordered.append(spanning[index][1])
    return ordered


def _render[T](data: bytes, pages: int | None, scale: Callable[[float, float], float], take: Callable[[Any], T]) -> list[T]:
    """Render the first `pages` pages (every page with None) at the scale of each page's size and return what `take` makes of each bitmap.

    One page and one bitmap at a time; the default format BGR, 3 channels, on white, the page's own rotation applied.
    """
    document = pdfium.PdfDocument(data)
    try:
        taken: list[T] = []
        for index in range(len(document) if pages is None else min(pages, len(document))):
            page = document[index]
            try:
                bitmap = page.render(scale=scale(*page.get_size()))  # pyright: ignore[reportArgumentType]
                try:
                    taken.append(take(bitmap))
                finally:
                    bitmap.close()
            finally:
                page.close()
        return taken
    finally:
        document.close()


def _png_scale(width: float, height: float) -> float:
    """Return the scale of `RENDER` for a page size: 180 dpi, capped so that the long edge PDFium renders is at most `_PNG_EDGE` pixels.

    pypdfium2 sizes the bitmap by rounding size times scale up (`math.ceil`), and the cap times the long edge can exceed
    `_PNG_EDGE` by a rounding error (1101 points: 2400.0000000000005), so the capped scale steps toward zero until it fits.
    """
    edge = max(width, height)
    scale = min(_PNG_DPI / 72, _PNG_EDGE / edge)
    while math.ceil(edge * scale) > _PNG_EDGE:
        scale = math.nextafter(scale, 0)
    return scale


def recognize_pages(data: bytes, threads: int) -> tuple[str, ...]:
    """Recognise the text of every page of a PDF by OCR.

    Parameters
    ----------
    data : bytes
        PDF bytes.
    threads : int
        Threads of onnxruntime (intra-op) and OpenCV; the CPUs allocated to the job.

    Returns
    -------
    tuple[str, ...]
        One text per page in page order, its lines in reading order joined with a newline; "" for a page without
        recognised text.

    Raises
    ------
    pypdfium2.PdfiumError
        If the bytes are no readable PDF; errors of the engine propagate as well.

    """
    recognise = _engine(threads)
    # RapidOCR takes a 3-channel ndarray as BGR unchanged (rapidocr/utils/load_image.py, convert_img); copied, because
    # the view shares the bitmap's buffer, which close() releases
    return tuple(_render(data, None, lambda _w, _h: _SCALE, lambda bitmap: "\n".join(_ordered(recognise(bitmap.to_numpy().copy()), bitmap.width))))


def render_pngs(data: bytes, pages: int) -> tuple[bytes, ...]:
    """Render the first `pages` pages of a PDF as the PNG images of `RENDER` (fewer for a shorter PDF), in page order.

    Raises
    ------
    pypdfium2.PdfiumError
        If the bytes are no readable PDF.

    """

    def png(bitmap: Any) -> bytes:  # noqa: ANN401 - an untyped pypdfium2 bitmap
        found = io.BytesIO()
        bitmap.to_pil().convert("RGB").save(found, format="PNG")
        return found.getvalue()

    return tuple(_render(data, pages, _png_scale, png))
