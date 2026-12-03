import gc
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from app.pipeline.models import LayoutRegion, LocalModelError, RenderedPage

_TEXT_PROMPT = (
    "Extract the text in the image."
)
_FORMULA_PROMPT = (
    "Extract the mathematical formula as LaTeX only. "
    "Do not explain it and do not add Markdown code fences."
)

ProgressCallback = Callable[[int, int], None]


@dataclass(frozen=True)
class OcrTask:
    """A single region waiting for recognition.

    Tasks from different pages are interchangeable, which is what allows the
    runner to hand the whole document over at once instead of one page at a
    time.
    """

    page_image: Path
    region: LayoutRegion
    exclude_bboxes: tuple[tuple[float, float, float, float], ...] = ()
    page: RenderedPage | None = None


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
    cache_version = "xiaomi-ocr-v3"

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
        return self.recognize_tasks(
            [
                OcrTask(
                    page_image=page_image,
                    region=region,
                    exclude_bboxes=exclude_bboxes,
                    page=page,
                )
                for region in regions
            ]
        )

    def recognize_tasks(
        self,
        tasks: list[OcrTask],
        *,
        on_progress: ProgressCallback | None = None,
        on_result: Callable[[int, str], None] | None = None,
    ) -> list[str]:
        """Recognise regions from any number of pages in one batched pass.

        Every call to ``generate`` pays for the vision tower and the prefill of
        the crop, so the goal is to fit as many regions as the GPU tolerates
        into each call. Grouping by prompt type (instead of by page) lets a
        page with three paragraphs and a formula still fill up a batch with
        paragraphs from the next page.
        """
        results = ["" for _task in tasks]
        if not tasks:
            return results

        grouped: dict[str, list[tuple[int, Image.Image]]] = {
            _TEXT_PROMPT: [],
            _FORMULA_PROMPT: [],
        }
        by_page: dict[Path, list[tuple[int, OcrTask]]] = {}
        for index, task in enumerate(tasks):
            by_page.setdefault(task.page_image, []).append((index, task))

        images: list[Image.Image] = []
        try:
            for page_image, page_tasks in by_page.items():
                image = Image.open(page_image)
                image.load()
                images.append(image)
                for index, task in page_tasks:
                    crop = crop_region_for_ocr(
                        image,
                        task.region,
                        exclude_bboxes=task.exclude_bboxes,
                    )
                    if crop.width == 0 or crop.height == 0:
                        continue
                    prompt = (
                        _FORMULA_PROMPT
                        if task.region.kind == "formula"
                        else _TEXT_PROMPT
                    )
                    grouped[prompt].append((index, crop))

            done = 0
            total = len(tasks)
            for prompt, items in grouped.items():
                for start in range(0, len(items), self.batch_size):
                    chunk = items[start : start + self.batch_size]
                    texts = self._generate_or_fallback(
                        [crop for _index, crop in chunk],
                        prompt,
                    )
                    for (index, _crop), text in zip(chunk, texts, strict=True):
                        results[index] = text.strip()
                        region = tasks[index].region
                        text = results[index]
                        if (
                            region.kind == "formula"
                            and text
                            and not text.startswith("$")
                        ):
                            results[index] = f"$${text}$$"
                        if on_result is not None:
                            on_result(index, results[index])
                    done += len(chunk)
                    if on_progress is not None:
                        on_progress(done, total)
        finally:
            for image in images:
                image.close()
        return results

    def _generate_or_fallback(
        self,
        crops: list[Image.Image],
        prompt: str,
    ) -> list[str]:
        try:
            outputs = self._generate_batch(crops, prompt)
            if len(outputs) != len(crops):
                raise RuntimeError(
                    f"OCR returned {len(outputs)} results for "
                    f"{len(crops)} regions"
                )
        except Exception:
            if len(crops) == 1:
                raise
            self._clear_cuda_cache()
            outputs = []
            for crop in crops:
                single = self._generate_batch([crop], prompt)
                if len(single) != 1:
                    raise RuntimeError(
                        f"OCR returned {len(single)} results for 1 region"
                    )
                outputs.extend(single)
        return outputs

    def _generate_batch(self, crops: list[Image.Image], prompt: str) -> list[str]:
        processor, model = self._load()
        processor.tokenizer.padding_side = "left"
        messages = self._build_messages(crops, prompt)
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
        crops: list[Image.Image],
        prompt: str,
    ) -> list[list[dict[str, Any]]]:
        # Crops are handed over as in-memory images: writing them to disk and
        # letting the processor read them back costs ~100 ms per page and
        # leaves hundreds of temp files behind.
        return [
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "url": crop},
                        {"type": "text", "text": prompt},
                    ],
                }
            ]
            for crop in crops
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
        model, processor = self._model, self._processor
        self._model = None
        self._processor = None
        del model
        del processor
        self._clear_cuda_cache()
