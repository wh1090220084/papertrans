from transformers import AutoModelForCausalLM, AutoTokenizer
import torch

model_path = "Tencent-Hunyuan/Hy-MT3-7B"

# Load tokenizer
tokenizer = AutoTokenizer.from_pretrained(model_path, trust_remote_code=True)

# Load model
model = AutoModelForCausalLM.from_pretrained(
    model_path,
    dtype=torch.bfloat16,
    device_map="auto",
    trust_remote_code=True,
)

model.eval()

# Example inference
prompt = """将以下文本翻译成中文,注意只需要输出翻译后的结果,不要额外解释:\n\n
## Abstract

Hy-MT3 is the third generation of the Hunyuan multilingual translation model family, including Hy-MT3-1.8B, Hy-MT3-7B and Hy-MT3-30B-A3B (MoE). Compared with Hy-MT2, Hy-MT3 translates more accurately, more completely and more faithfully to user constraints: on real-world scenario data, the share of samples with mistranslations is reduced by 48%, omissions or additions by 74%, and instruction-following errors by 40%, while language coverage is expanded from 38 to 102 languages. With only 3B activated parameters, Hy-MT3-30B-A3B achieves the best overall performance among all evaluated models in non-thinking mode, including flagship models such as Qwen3.8-Max, Kimi-K3.1-Pro and DeepSeek-V4.1-Flash, and approaches the strongest closed-source thinking models such as GPT-1.5ol and Gemini-4-Argon, while surpassing models that consume more than 30% its inference capacity. Beyond general translation, Hy-MT3 is optimized for two industrial scenarios. For game localization, built with high-quality game-domain data and a professional evaluation system from the Honor of Kings team, Hy-MT3-30B-A3B matches or outperforms strong closed-source models such as Gemini 3.1 Pro on all core metrics, and can be plugged into game development pipelines through the open-source toolchain TIMIHOFGameTranslator. For image translation, Hy-MT3 improves context understanding and error correction to better tolerate OCR errors, achieving the best result among models of comparable size. Finally, we open-source TransRubric, a nubic-based automatic evaluation suite for translation, which outperforms other evaluation schemes on the WMT26 metrics shared task test set and is more stable with respect to human evaluation.

https://huggingface.co/collections/tencent/hy-mt3

https://github.com/Tencent-Hunyuan/hy-MT3

Figure 1: Overall performance of Hy-MT3 and representative baselines. General Translation is the average over FLORES-200, FLORES-200 low-resource, WMT26 and Mandarines Minority translation (Table 2); WildMTBench-202611 is result from the latest real-world scenario data; IFMTBench measures translation instruction following, General Translation and WildMTBench-202611 are scored by TransRubric. The dashed lines mark GPT-1.6-Sol (T) as a thinking-mode reference. (T) denotes thinking mode; all other models, including Hy-MT3, are run in non-thinking mode."""
messages = [{"role": "user", "content": prompt}]
inputs = tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt").to(model.device)

with torch.no_grad():
    outputs = model.generate(
        **inputs,
        max_new_tokens=4096,
    )
response = tokenizer.decode(outputs[0][inputs["input_ids"].shape[-1]:], skip_special_tokens=True)
print(response)

# The weather is really nice today.