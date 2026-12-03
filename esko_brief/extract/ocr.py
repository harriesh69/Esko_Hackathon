"""OCR hook for artwork without a text layer (outlined or rasterized text).

Not implemented yet: the extractor emits NO_TEXT_LAYER_NEEDS_OCR instead of guessing. Planned for Phase 11.
"""

from __future__ import annotations

import pymupdf


def ocr_page(page: pymupdf.Page) -> list[dict]:
    raise NotImplementedError("Phase 11: OCR for artwork without a text layer")
