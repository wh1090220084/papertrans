import argparse
import json
import os

import paddle  # noqa: F401

from app.pipeline.pp_structure import install_modelscope_stub

install_modelscope_stub()

from paddlex import create_model  # noqa: E402

# PP-DocLayoutV4 detects 25 block classes: it separates ``display_formula``
# from the trailing ``formula_number``, keeps inline math inside ``text``, and
# emits a reading ``order`` for every box. PP-StructureV3's own default is
# still PP-DocLayout_plus-L, so the model has to be requested by name.
DEFAULT_LAYOUT_MODEL = "PP-DocLayoutV4"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--model-name", default=None)
    args = parser.parse_args()

    payload = json.loads(input())
    model_name = (
        args.model_name
        or os.environ.get("PAPERTRANS_LAYOUT_MODEL")
        or DEFAULT_LAYOUT_MODEL
    )
    model = create_model(model_name=model_name, device=args.device)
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
                    # None means the model does not predict reading order, and
                    # the parser falls back to its geometric heuristic.
                    "block_order": (
                        None if box.get("order") is None else int(box["order"])
                    ),
                    "block_score": float(box["score"]),
                }
                for box in boxes
            ],
        }

    print("PAPERTRANS_PP_STRUCTURE_JSON:" + json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
