import argparse
import json

import paddle  # noqa: F401

from app.pipeline.pp_structure import install_modelscope_stub

install_modelscope_stub()

from paddlex import create_model
from paddlex.inference.pipelines import load_pipeline_config


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    payload = json.loads(input())
    config = load_pipeline_config("PP-StructureV3")["SubModules"]["LayoutDetection"]
    model = create_model(
        model_name=str(config["model_name"]),
        model_dir=config.get("model_dir"),
        device=args.device,
    )
    results: dict[str, dict] = {}
    for item in payload:
        page_number = str(item["page_number"])
        print(f"PAPERTRANS_PP_STRUCTURE_PAGE:{page_number}", flush=True)
        result = next(iter(model.predict(item["image_path"])), None)
        if result is None:
            results[page_number] = {
                "width": 0,
                "height": 0,
                "parsing_res_list": [],
            }
            continue
        input_image = result["input_img"]
        height, width = input_image.shape[:2]
        boxes = result.get("boxes") or []
        results[page_number] = {
            "width": int(width),
            "height": int(height),
            "parsing_res_list": [
                {
                    "block_label": str(box["label"]),
                    "block_bbox": [float(value) for value in box["coordinate"]],
                    "block_content": "",
                    "block_order": order,
                    "block_score": float(box["score"]),
                }
                for order, box in enumerate(boxes)
            ],
        }

    print("PAPERTRANS_PP_STRUCTURE_JSON:" + json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
