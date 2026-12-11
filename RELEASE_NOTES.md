# PaperTrans 1.0.0

本地部署的学术论文翻译工作台：把 PDF 拆成带类型的区域，逐区域做版面分析、OCR 和翻译，最后重排成可编辑的 Markdown。

这是第一个正式版本。功能边界、环境要求和缓存格式在这一版固定下来，之后按 SemVer 走；`0.1.0` 到 `1.0.0` 之间没有对外接口变化，只有性能与稳定性的收口。

---

## 亮点

- **公式不变成截图**：行间公式识别为 LaTeX，带 `\tag{n}` 原编号；行内公式留在正文里，跟着句子一起翻译。
- **双栏和跨页不再是坑**：按模型给出的阅读顺序读，被页面切断的 `con-` + `struction` 只翻译一次。
- **译法不漂移**：术语表在翻译前先换成占位符，还原时写回固定译法，标题和正文不会一个「训练」一个「培训」。
- **能断点续跑**：渲染、版面、OCR、翻译四段都落盘，失败重试只补没做过的部分。
- **可以读完再讲**：可选的论文导读按章节逐节生成，带原文引用和页码，结尾附 30 秒 / 3 分钟讲稿。

## 新增能力

### 输入

- 三种入口：arXiv 页面或 PDF 直链、本地上传（100 MB 以内）、服务器本机路径。
- 目标语言覆盖 Hy-MT3 的全部 102 种，可按中文名、英文名或语言代码搜索。

### 版面与识别

- 版面分析升级到 **PP-DocLayoutV4**：标出 25 类区域（正文、标题、图片、表格、行间公式等），并直接采用模型预测的阅读顺序；模型不提供顺序时退回「按栏切分再按纵坐标排序」。
- 区域识别使用 **Xiaomi-OCR-0**，公式直接输出 LaTeX，右侧公式编号并入同一块。
- 图片、表格整块裁切保存为 PNG，不参与翻译，保证像素与原文一致。

### 翻译与术语

- **Hy-MT3-7B** 逐块翻译，块级结果即时落库，中断后不会重做已完成的块。
- 占位符保护：公式、引用编号、URL、DOI、代码标识符先替换成 `[[PT_<nonce>_0000]]`，译文里占位符数量不对会报错重试，而不是悄悄丢公式。
- **术语表锁定**：内置 35 个高频术语（训练、推理、评估、蒸馏等），默认对中文生效；`data/glossary.json` 可覆盖或补充，同名条目优先。改完重新处理同一篇，缺了固定译法的旧块会自动重译。

### 汇总与阅读

- 汇总阶段处理左栏→右栏排序、跨页续写合并、行内公式去重、标题规范化，输出 `translated.md` 与 `assets/`。
- 四种阅读模式：总结、并排、原文、译文；公式用 KaTeX 渲染，编号与原文一致。
- 导出 Markdown 和图片资源，生成过导读的话 `overview.md` 一并打包。
- 论文库支持自定义节点和拖拽归类。

### 论文导读（可选）

- 按论文章节逐节生成中文导读：开头一段总述，每节附一句原文引用和页码，结尾折叠一份 30 秒 / 3 分钟的讲稿。
- 左下角「模型接口」配置页支持 OpenAI 兼容接口：填地址、密钥、模型名（可一键拉取列表）、思考强度，并能「测试连接」当场报出耗时。
- 密钥只存在本机 `data/papertrans.db`，接口不回传，页面只显示末四位；界面保存的值按字段覆盖环境变量。
- 功能默认关闭，不配置就不会发出任何请求，论文正文不出本机。

### 任务管理

- 多篇论文按创建顺序排队，同一时刻只处理一篇，状态标签显示「排队中 · 第 N 位」；「只有一个在跑」由数据库条件更新保证，多进程也不会并行。
- 排队中的任务可以取消（认领与取消是原子的，撞上会返回 409），已开始的只能等结束或失败后再删。
- 服务重启后，处理中的任务回到队列重新开始，已完成的阶段照常复用。
- 每个任务在自己目录下留 `pipeline.log`：各阶段耗时、显存峰值、失败 traceback，最后附一段汇总。
- 任务结束后释放模型权重，空闲时不占着 15 GB 显存；需要连续处理多篇可以开 `PAPERTRANS_KEEP_MODELS_LOADED=1`。
- 20 分钟没有进度由看门狗判定卡死并退出进程，重启后从缓存接着跑。

## 性能

这一版主要精力花在「等」上，四处都有实测数据：

| 环节 | 之前 | 1.0.0 | 依据 |
| --- | --- | --- | --- |
| 版面分析 | PP-DocLayout_plus-L | PP-DocLayoutV4 | 同篇 46 页：区域 456 → 401，重复段落 108 → 2 |
| OCR 组批 | 按页、batch 4 | 跨页组批、batch 12 | 38 页 / 305 区域：19m19s → 8m45s，每区域 4.60s → 2.07s |
| 翻译 | 单块推理 | 8 块一批 | 单块 7.6s → 1.1s；批 4 → 8 时单块 1.00s → 0.50s |
| 空闲显存 | 常驻约 15 GB | 任务结束即释放 | 空闲回落到 0.2 GB 量级 |
| 单篇端到端 | 30 分钟量级 | **14 分 38 秒** | 38 页论文完整跑完 |

原理不复杂：OCR 按整篇组批，不再每页重付一次视觉编码；翻译把多个块放进同一批，7B 的权重只读一遍。批大小不改变识别结果（79 个区域在 batch 4/8/12/16 下输出完全一致），显存不足时自动回退到逐区域、逐块推理。

## 修复

- 启动脚本收尾改为按进程组清理，不再留下占着 8000 端口的孤儿进程。
- 删除接口不再因为目录删不掉而静默留垃圾：记录删除后目录若仍存在，会写一条 warning 到 `api.log`，说明哪个目录、为什么。
- 修正了一处界面显示问题，并补上任务删除入口。

## 已知限制

- 译文是重新排版的 Markdown，不复制原 PDF 的精确页面坐标。
- 图片和表格内容不翻译，表格保留为裁切图片。
- 单用户本地部署，不含登录、权限和多租户隔离。
- GPU 任务串行执行，多篇论文只能排队。
- 导读依赖外部大模型接口，离线环境除非自建 OpenAI 兼容服务；翻译本身完全在本机。
- 页码定位靠 OCR 文本匹配，个别章节起止页可能偏一页；找不到时不显示页码，也不猜。
- **Windows 上 OCR 已接近上限**：`causal-conv1d` 与 `flash-linear-attention` 没有可用轮子（前者编译失败，后者的加速 kernel 依赖 triton），Xiaomi-OCR-0 的线性注意力只能走纯 PyTorch 实现，所以 batch 12 基本就是这套环境下的实际速度。Linux + triton 或专用推理框架能拿到这部分收益。

## 安装

环境要求：Python 3.12、Node.js 20+、NVIDIA GPU（建议 24 GB 显存），Windows / Linux 均可。

模型放项目根目录：`Tencent-Hunyuan/Hy-MT3-7B`、`xiaomi-research/Xiaomi-OCR-0`；版面模型 PP-DocLayoutV4 首次运行自动下载到 PaddleX 缓存（约 135 MB）。

```powershell
conda create -n paper2trans python=3.12 -y
conda activate paper2trans
pip install -r backend/requirements.txt
npm --prefix frontend install
```

启动：Windows 用 `scripts/dev.ps1`，Linux / macOS 用 `scripts/dev.sh`，或手动 `uvicorn app.main:app --app-dir backend`。

首次发布，没有破坏性变更，也没有旧数据需要迁移。从开发过程中的中间版本升级时，版面与 OCR 缓存会因为版本号变化重新计算一次，翻译块仍然复用。

## 验证

- 后端：264 个测试通过。
- 前端：`typecheck`、`vitest`、`playwright` 端到端检查通过。
- 真实模型冒烟：`scripts/smoke_real_pipeline.py`。

---

## English summary

PaperTrans is a locally deployed workbench for translating academic papers. Instead of treating a page as one image or one text stream, it splits the page into typed regions, runs layout analysis (PP-DocLayoutV4), OCR (Xiaomi-OCR-0, formulas as LaTeX) and translation (Hy-MT3-7B) per region, then re-assembles a clean, editable Markdown document.

**Highlights**

- Formulas stay as LaTeX with their original numbering, not screenshots.
- Two-column reading order and cross-page hyphenation are handled; a sentence split by a page break is translated once.
- A glossary lock keeps terminology identical in headings and body text, independently of what the model would prefer.
- Every stage is cached on disk, so a failed run resumes instead of restarting.
- An optional, chapter-by-chapter reading guide with page anchors can be generated through any OpenAI-compatible endpoint (off by default; translation itself never leaves the machine).

**Performance in this release**

- Layout: PP-DocLayout_plus-L → PP-DocLayoutV4; on a 46-page paper, regions 456 → 401 and duplicated paragraphs 108 → 2.
- OCR: page-batched → document-batched (batch 12); a 38-page paper went from 19m19s to 8m45s (4.60s → 2.07s per region).
- Translation: 8 blocks per batch; per-block time 7.6s → 1.1s.
- End to end, the same 38-page paper now finishes in 14m38s.
- Model weights are released when the queue goes idle instead of holding ~15 GB.

**Known limitations**

- Output is re-flowed Markdown, not a coordinate-faithful PDF.
- Images and tables are kept as crops and are not translated.
- Single-user local deployment; jobs run one at a time on one GPU.
- On Windows, `causal-conv1d` and `flash-linear-attention` cannot be built, so OCR falls back to pure PyTorch kernels and batch 12 is effectively the ceiling there.

**Requirements**: Python 3.12, Node.js 20+, an NVIDIA GPU (24 GB recommended), plus the Hy-MT3-7B and Xiaomi-OCR-0 weights in the project root. No breaking changes; this is the first tagged release.
