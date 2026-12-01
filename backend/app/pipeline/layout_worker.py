import argparse
import json
from pathlib import Path

import cv2  # noqa: F401
from doclayout_yolo import YOLOv10

from app.pipeline.layout import LABEL_MAP, region_to_dict


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--confidence", type=float, required=True)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    payload = json.loads(input())
    print("PAPERTRANS_LAYOUT_LOADING", flush=True)
    model = YOLOv10(str(Path(args.model)))
    results: dict[str, list[dict]] = {}
    for item in payload:
        print(f"PAPERTRANS_LAYOUT_PREDICT:{item['page_number']}", flush=True)
        prediction = model.predict(
            item["image_path"],
            imgsz=1024,
            conf=args.confidence,
            device=args.device,
            verbose=False,
        )[0]
        print(f"PAPERTRANS_LAYOUT_PREDICTED:{item['page_number']}", flush=True)
        names = prediction.names
        regions: list[dict] = []
        for box in prediction.boxes:
            class_index = int(box.cls[0].item())
            raw_label = names[class_index] if isinstance(names, dict) else names[class_index]
            kind = LABEL_MAP.get(str(raw_label).lower())
            if kind is None:
                continue
            regions.append(
                region_to_dict(
                    kind,
                    tuple(float(value) for value in box.xyxy[0].tolist()),
                    float(box.conf[0].item()),
                )
            )
        results[str(item["page_number"])] = sorted(
            regions,
            key=lambda region: (region["bbox"][1], region["bbox"][0]),
        )

    print("PAPERTRANS_LAYOUT_JSON:" + json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
