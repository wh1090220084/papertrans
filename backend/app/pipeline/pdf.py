import os
from pathlib import Path
from uuid import uuid4

import pymupdf
from PIL import Image

from app.pipeline.artifacts import (
    build_cache_key,
    file_sha256,
    read_json_cache,
    write_json_atomic,
)
from app.pipeline.models import RenderedPage


class PdfRenderer:
    cache_version = "pdf-render-v2"

    def __init__(self, dpi: int = 180) -> None:
        self.dpi = dpi

    def render(self, pdf_path: Path, output_dir: Path) -> list[RenderedPage]:
        pdf_path = Path(pdf_path)
        output_dir = Path(output_dir)
        if not pdf_path.is_file():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")

        source_sha256 = file_sha256(pdf_path)
        cache_key = build_cache_key(
            source_sha256,
            str(self.dpi),
            self.cache_version,
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = output_dir / "manifest.json"
        cached = self._load_manifest(
            manifest_path,
            output_dir,
            cache_key,
            source_sha256,
            self.dpi,
            self.cache_version,
        )
        if cached is not None:
            return cached

        pages: list[RenderedPage] = []
        scale = self.dpi / 72
        with pymupdf.open(pdf_path) as document:
            for index, page in enumerate(document):
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                image_path = output_dir / f"page-{index + 1:04d}.png"
                temporary = output_dir / f".{image_path.stem}.{uuid4().hex}.tmp.png"
                try:
                    pixmap.save(temporary)
                    os.replace(temporary, image_path)
                finally:
                    temporary.unlink(missing_ok=True)
                pages.append(
                    RenderedPage(
                        page_number=index + 1,
                        image_path=image_path,
                        width=pixmap.width,
                        height=pixmap.height,
                        text=page.get_text("text").strip(),
                    )
                )
        write_json_atomic(
            manifest_path,
            {
                "cache_key": cache_key,
                "source_sha256": source_sha256,
                "dpi": self.dpi,
                "renderer_version": self.cache_version,
                "pages": [
                    {
                        "page_number": page.page_number,
                        "image": page.image_path.name,
                        "image_sha256": file_sha256(page.image_path),
                        "width": page.width,
                        "height": page.height,
                        "text": page.text,
                    }
                    for page in pages
                ],
            },
        )
        return pages

    @staticmethod
    def _load_manifest(
        manifest_path: Path,
        output_dir: Path,
        cache_key: str,
        source_sha256: str,
        dpi: int,
        renderer_version: str,
    ) -> list[RenderedPage] | None:
        payload = read_json_cache(manifest_path)
        if (
            payload is None
            or payload.get("cache_key") != cache_key
            or payload.get("source_sha256") != source_sha256
            or payload.get("dpi") != dpi
            or payload.get("renderer_version") != renderer_version
        ):
            return None
        raw_pages = payload.get("pages")
        if not isinstance(raw_pages, list) or not raw_pages:
            return None

        pages: list[RenderedPage] = []
        try:
            for expected_page_number, item in enumerate(raw_pages, start=1):
                if int(item["page_number"]) != expected_page_number:
                    return None
                image_name = item["image"]
                if not isinstance(image_name, str) or Path(image_name).name != image_name:
                    return None
                image_path = output_dir / image_name
                if not image_path.is_file():
                    return None
                if file_sha256(image_path) != item["image_sha256"]:
                    return None
                with Image.open(image_path) as image:
                    image.load()
                    if image.size != (int(item["width"]), int(item["height"])):
                        return None
                pages.append(
                    RenderedPage(
                        page_number=int(item["page_number"]),
                        image_path=image_path,
                        width=int(item["width"]),
                        height=int(item["height"]),
                        text=str(item["text"]),
                    )
                )
        except (OSError, TypeError, ValueError, KeyError):
            return None
        return pages
