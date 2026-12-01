import gc
from pathlib import Path
from typing import Any
from uuid import uuid4

from PIL import Image, ImageDraw

from app.pipeline.models import LayoutRegion, LocalModelError, RenderedPage

_TEXT_PROMPT = (
    "Extract all visible text from this document region in natural reading order. "
    "Represent mathematical formulas as LaTeX. Return only the extracted content."
)
_FORMULA_PROMPT = (
    "Extract the mathematical formula as LaTeX only. "
    "Do not explain it and do not add Markdown code fences."
)


def crop_region_for_ocr(
    image: Image.Image,
    region: LayoutRegion,
    *,
    exclude_bboxes: tuple[tuple[float, float, float, float], ...] = (),
) -> Image.Image:
    crop_box = (
        max(0, round(region.bbox[0])),
        max(0, round(region.bbox[1])),
        min(image.width, round(region.bbox[2])),
        min(image.height, round(region.bbox[3])),
    )
    crop = image.crop(crop_box)
    draw = ImageDraw.Draw(crop)
    for excluded in exclude_bboxes:
        x1 = max(crop_box[0], round(excluded[0]) - 2)
        y1 = max(crop_box[1], round(excluded[1]) - 2)
        x2 = min(crop_box[2], round(excluded[2]) + 2)
        y2 = min(crop_box[3], round(excluded[3]) + 2)
        if x2 <= x1 or y2 <= y1:
            continue
        draw.rectangle(
            (
                x1 - crop_box[0],
                y1 - crop_box[1],
                x2 - crop_box[0],
                y2 - crop_box[1],
            ),
            fill="white",
        )
    return crop


class XiaomiOcrEngine:
    cache_version = "xiaomi-ocr-v2"

    def __init__(
        self,
        model_path: Path,
        *,
        device: str | None = None,
        batch_size: int = 4,
    ) -> None:
        self.model_path = Path(model_path)
        if not self.model_path.is_dir():
            raise LocalModelError(f"Xiaomi OCR model not found: {self.model_path}")
        self.device = device
        self.batch_size = max(1, batch_size)
        self._processor: Any | None = None
        self._model: Any | None = None

    def _load(self) -> tuple[Any, Any]:
        if self._processor is None or self._model is None:
            import torch
            from transformers import AutoModelForImageTextToText, AutoProcessor

            if self.device is None:
                self.device = "cuda" if torch.cuda.is_available() else "cpu"
            dtype = torch.float16 if self.device.startswith("cuda") else torch.float32
            self._processor = AutoProcessor.from_pretrained(str(self.model_path))
            self._model = (
                AutoModelForImageTextToText.from_pretrained(str(self.model_path), dtype=dtype)
                .to(self.device)
                .eval()
            )
        return self._processor, self._model

    def recognize(
        self,
        page_image: Path,
        region: LayoutRegion,
        *,
        page: RenderedPage | None = None,
        exclude_bboxes: tuple[tuple[float, float, float, float], ...] = (),
    ) -> str:
        results = self.recognize_many(
            page_image,
            [region],
            page=page,
            exclude_bboxes=exclude_bboxes,
        )
        return results[0] if results else ""

    def recognize_many(
        self,
        page_image: Path,
        regions: list[LayoutRegion],
        *,
        page: RenderedPage | None = None,
        exclude_bboxes: tuple[tuple[float, float, float, float], ...] = (),
    ) -> list[str]:
        tasks: list[tuple[int, Path, str]] = []
        try:
            with Image.open(page_image) as image:
                for index, region in enumerate(regions):
                    crop = crop_region_for_ocr(
                        image,
                        region,
                        exclude_bboxes=exclude_bboxes,
                    )
                    if crop.width == 0 or crop.height == 0:
                        continue
                    crop_path = page_image.parent / f"ocr-{uuid4().hex}.png"
                    crop.save(crop_path)
                    tasks.append(
                        (
                            index,
                            crop_path,
                            _FORMULA_PROMPT
                            if region.kind == "formula"
                            else _TEXT_PROMPT,
                        )
                    )

            results = ["" for _region in regions]
            cursor = 0
            while cursor < len(tasks):
                prompt = tasks[cursor][2]
                end = cursor + 1
                while (
                    end < len(tasks)
                    and len(tasks[cursor:end]) < self.batch_size
                    and tasks[end][2] == prompt
                ):
                    end += 1
                batch = tasks[cursor:end]
                batch_indices = [item[0] for item in batch]
                crop_paths = [item[1] for item in batch]
                texts = self._generate_or_fallback(crop_paths, prompt)
                for index, text in zip(batch_indices, texts, strict=True):
                    results[index] = text.strip()
                cursor = end

            for index, region in enumerate(regions):
                text = results[index]
                if region.kind == "formula" and text and not (
                    text.startswith("$$") or text.startswith("$")
                ):
                    results[index] = f"$${text}$$"
            return results
        finally:
            for _index, crop_path, _prompt in tasks:
                crop_path.unlink(missing_ok=True)

    def _generate_or_fallback(
        self,
        crop_paths: list[Path],
        prompt: str,
    ) -> list[str]:
        try:
            outputs = self._generate_batch(crop_paths, prompt)
            if len(outputs) != len(crop_paths):
                raise RuntimeError(
                    f"OCR returned {len(outputs)} results for "
                    f"{len(crop_paths)} regions"
                )
        except Exception:
            if len(crop_paths) == 1:
                raise
            self._clear_cuda_cache()
            outputs = []
            for crop_path in crop_paths:
                single = self._generate_batch([crop_path], prompt)
                if len(single) != 1:
                    raise RuntimeError(
                        f"OCR returned {len(single)} results for 1 region"
                    )
                outputs.extend(single)
        return outputs

    def _generate_batch(self, crop_paths: list[Path], prompt: str) -> list[str]:
        processor, model = self._load()
        processor.tokenizer.padding_side = "left"
        messages = self._build_messages(crop_paths, prompt)
        inputs = processor.apply_chat_template(
            messages,
            tokenize=True,
            add_generation_prompt=True,
            return_dict=True,
            return_tensors="pt",
            processor_kwargs={"padding": True},
        ).to(self.device)
        import torch

        with torch.inference_mode():
            output = model.generate(**inputs, max_new_tokens=2048, do_sample=False)
        new_tokens = output[:, inputs["input_ids"].shape[1] :]
        return [
            text.strip()
            for text in processor.batch_decode(
                new_tokens,
                skip_special_tokens=True,
            )
        ]

    @staticmethod
    def _build_messages(
        crop_paths: list[Path],
        prompt: str,
    ) -> list[list[dict[str, Any]]]:
        return [
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "url": str(crop_path)},
                        {"type": "text", "text": prompt},
                    ],
                }
            ]
            for crop_path in crop_paths
        ]

    @staticmethod
    def _clear_cuda_cache() -> None:
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass

    def unload(self) -> None:
        self._model = None
        self._processor = None
