# PaperTrans

PaperTrans 是一个面向学术论文的本地翻译工作台。它可以接收论文链接、PDF
上传或服务器本机 PDF 路径，使用本地模型完成版面分析、OCR 和翻译，最终生成
可阅读、可继续编辑、可导出的 Markdown 译文。

平台优先考虑本地部署和可恢复处理：PDF 渲染、版面分析、OCR 和翻译结果都会
按阶段保存。失败重试时不会从头重做所有任务。

![论文库与新建任务](assets/readme/library.png)

左侧是自定义节点，可以按课题把论文归类；中间是任务列表和新建任务面板，支持
论文链接、上传 PDF、服务器本机路径三种输入，目标语言可在 Hy-MT3 支持的 102
种语言里搜索。

## 为什么不是“直接翻译 PDF”

通用的 PDF 翻译工具通常把整页当成一张图或一段流式文本处理，结果往往是双栏
被读成一行、公式变成乱码、图表被拼进正文。PaperTrans 反过来做：**先把页面拆
成带类型的区域，再按区域识别和翻译，最后重新排版成 Markdown**。

这样做的直接好处：

- 公式以 LaTeX 保存，译文里仍然是可检索、可复制的数学表达式，而不是截图。
- 图片和表格保持原始裁切，位置由阅读顺序决定，不受段落长短影响。
- 双栏论文先读左栏再读右栏，被页面切断的句子会自动接回去。
- 译文是纯 Markdown，可以继续编辑、进 Git、贴进任何 Markdown 编辑器。

## 版面分析长什么样

![页面图片与版面检测结果](assets/readme/layout-detection.png)

左边是渲染出来的页面图片，右边是版面检测结果：每个区域都带类别（正文、标题、
图片、表格、公式）和置信度。平台据此决定谁进翻译、谁要裁图、谁按公式处理：

- 正文、标题、摘要进入 OCR → 翻译流水线。
- 图片、表格整块裁切保存为 PNG，不参与翻译。
- 公式区域单独识别为 LaTeX；正文里的行内公式和单独成块的公式会做去重，
  避免同一段公式既在段落里出现一次、又单独占一行。

## 译文长什么样

原文（OCR 结果，公式已还原为 LaTeX）：

```text
For methods based on learnable query \(Q\), such as the vectorized model
MapTR series (Liao et al. 2023b), we propose HPQuery of three operations:
addition, replacement, and concatenation, as shown in Figure 4 right.
Specifically, \(Q\) is typically composed of two parts,
\(Q = \{q_{ij}\}_{i=0,j=0}^{m,n} = \{q_i^{ins} + q_j^{pt}\}_{i=0,j=0}^{m,n}\),
\(q_i^{ins}\) and \(q_i^{pt}\) representing the learnable queries at the
instance-level and point-level respectively.
```

译文（Markdown，公式保留为 `$...$` 和 `$$...$$`）：

```markdown
对于基于可学习查询 $Q$ 的方法，例如向量化模型 MapTR 系列（Liao et al.
2023b），我们提出由加法、替换和连接三种操作构成的 HPQuery，如图 4 右所示。
具体而言，$Q$ 通常由两部分组成，
$Q = \{q_{ij}\}_{i=0,j=0}^{m,n} = \{q_i^{ins} + q_j^{pt}\}_{i=0,j=0}^{m,n}$、
$q_i^{ins}$ 和 $q_i^{pt}$ 分别表示实例级和点级的可学习查询。

$$
q_{ij}^* = concat[ q_i^{ins}, \, f_i^{ins} ] + concat[ q_j^{pt}, \, f_j^{pt} ]. \tag{10}
$$
```

前端用 `react-markdown` + `remark-math` + `rehype-katex` 渲染，行间公式带编号，
和论文里的编号保持一致：

![译文阅读界面](assets/readme/reader.png)

## 处理流程

![处理管线](assets/readme/pipeline.png)

<!-- 管线图源文件：assets/readme/pipeline.svg，改完重新导出 pipeline.png 即可 -->

| 阶段 | 做什么 | 产物 |
| --- | --- | --- |
| 输入 | 链接直下、上传 PDF，或读取服务器本机路径；校验后落到论文目录 | `source.pdf` |
| 页面渲染 | PDF 拆成逐页 PNG，后续识别都在图片上完成 | `rendered/page-0001.png` |
| 版面分析 | PP-StructureV3 标出标题、段落、图片、表格、公式，并给出阅读顺序 | `analysis/layout.json` |
| 区域 OCR | Xiaomi-OCR-0 按区域批量识别，公式直接输出 LaTeX | `analysis/ocr/page-0001.json` |
| 占位符保护 | 公式、引用编号、URL、DOI、代码标识符先换成占位标记 | 内存中的块文本 |
| 逐块翻译 | Hy-MT3-7B 按块翻译，块级结果即时落库 | `translation_blocks` 表 |
| 汇总排版 | 左栏→右栏排序、跨页续写合并、公式去重、标题规范化 | `translated.md` + `assets/` |
| 阅读与导出 | 原文/译文/并排三种模式；导出 Markdown 与图片资源 | 浏览器 / 下载 |

每个阶段都会落盘，缓存键由源 PDF 指纹、渲染参数、版面/OCR 版本和页面内容
共同决定：命中就跳过，只有缺失或版本变化的阶段才会重算。服务重启时，未完成
的任务会自动回到队列。

## 几个容易踩坑的处理

论文 PDF 有几类“看起来没问题、翻出来却是错的”情况，平台里做了针对性处理：

- **双栏顺序**：按栏切分再按纵坐标排序，横跨两栏的图片/表格单独按位置插入，
  避免右栏内容被插到左栏句子中间。
- **跨页续写**：上一页结尾没有句号、下一页以连字符或小写字母开头时合并成一个
  段落，因此 `con-` + `struction` 这类断词只翻译一次。
- **行内公式去重**：版面检测常把段落里的行内公式单独框出来，导致同一公式既在
  段落里、又单独占一行。汇总阶段会把“内容已经在相邻段落里出现过”的公式块丢弃，
  并容忍 OCR 噪声（如 `\dot{A}P` vs `AP`）。
- **占位符保护**：不可翻译的片段先替换成 `[[PT_<nonce>_0000]]`；译文里占位符
  数量不对会直接报错重试，而不是悄悄丢公式。
- **表格与图片**：只裁图不重排，保证图表内容和原文像素一致。

## 功能概览

- 支持论文 URL、PDF 上传和服务器本机路径三种输入方式。
- 支持 Hy-MT3 的全部 102 种目标语言，可按中文名、英文名或语言代码搜索。
- 使用 PP-StructureV3 分析标题、段落、图片、表格和公式区域。
- 使用 Xiaomi-OCR-0 识别文字和公式，并支持小批量 OCR。
- 使用 Hy-MT3-7B 进行逐块翻译。
- 保留图片、表格、引用编号、URL、DOI、代码标识符和公式。
- 支持原文、译文和并排三种阅读模式。
- 支持自定义节点、拖拽归类和 Markdown 资源导出。
- 保存每个处理阶段，支持失败重试和缓存复用。

## 论文目录与缓存

各阶段都会写入论文目录：

```text
data/papers/<translation-id>/
  source.pdf
  rendered/
    manifest.json
    page-0001.png
  analysis/
    layout.json
    ocr/
      page-0001.json
  assets/
  source.md
  translated.md
```

再次处理同一 PDF 时，平台会校验源 PDF、渲染结果、版面结果、OCR 版本和页面
内容。匹配的阶段会被直接复用。

## 译文格式

最终输出是重新排版的 Markdown，不复制原 PDF 的精确页面坐标。

- 论文标题使用 `#`。
- 章节标题使用 `##`。
- 行内公式使用 `$...$`。
- 行间公式使用 `$$...$$`，多行公式保留成 `align` 环境，带编号的公式写回 `\tag{}`。
- 图片和表格保存为原始裁切图片。
- 引用编号、URL、DOI 和代码标识符在翻译后恢复。
- LaTeX 的 `\textbf`、`\section`、`\text` 和裸 `align*` 等 OCR 包装会在汇总
  阶段转换为 Markdown。
- 含多个 URL 的脚注环境会转换为 Markdown 有序列表。
- 段落内的行内公式不会被重复输出成行间公式；跨页断开的段落在译文里是一个
  完整段落。

前端使用 `react-markdown`、`remark-math`、`rehype-katex` 和 KaTeX 渲染公式。

## 环境要求

推荐环境：

- Windows / Linux
- Python 3.12
- Node.js 20 或更高版本
- NVIDIA GPU
- 建议 24 GB 显存

已验证的本地 Python 环境（Windows）：

```text
C:\Users\wh109\.conda\envs\paper2trans\python.exe
```

其他机器可以使用自己的虚拟环境或 Conda 环境，但 Python 版本需要为 3.12。
Linux 下 `scripts/dev.sh` 会自动按 `$CONDA_PREFIX`、`.venv`、`python3.12` 的顺序
找解释器，也可以用 `PAPERTRANS_PYTHON` 指定。

## 模型目录

以下模型需要放在项目根目录：

```text
Tencent-Hunyuan/
  Hy-MT3-7B/

xiaomi-research/
  Xiaomi-OCR-0/
```

PP-StructureV3 使用 PaddleX 模型。首次运行会自动下载到本机 PaddleX 缓存，
通常位于：

```text
C:\Users\<user>\.paddlex\official_models
```

## 安装

### 1. 创建 Python 环境

```powershell
conda create -n paper2trans python=3.12 -y
conda activate paper2trans
```

### 2. 安装后端依赖

```powershell
python -m pip install -e "backend[inference,ppstructure,test]"
```

确认 PyTorch 可以使用 CUDA：

```powershell
python -c "import torch; print(torch.__version__); print(torch.cuda.is_available())"
```

如果系统使用 NVIDIA GPU，请根据本机 CUDA 版本安装 PyTorch。

安装 PaddlePaddle GPU 版本：

```powershell
python -m pip install paddlepaddle-gpu==3.3.1 -i https://www.paddlepaddle.org.cn/packages/stable/cu126/
```

### 3. 安装前端依赖

```powershell
npm --prefix frontend install
```

### 4. 安装浏览器测试依赖

仅运行 Playwright 端到端测试时需要：

```powershell
npx --prefix frontend playwright install chromium
```

## 启动

### 方式一：Linux / macOS 一键启动

```bash
chmod +x scripts/dev.sh   # 首次执行一次
./scripts/dev.sh
```

脚本会先找到可用的 Python 3.12（`$CONDA_PREFIX` → `.venv` → `python3.12` 依次尝试），
确认 `npm` 与前端依赖已就绪、端口没被占用，然后后台拉起 API 和 Vite（前端输出照常显示在终端）。
后端就绪后才打印访问地址，按 `Ctrl+C` 会把前后端一起停掉。

常用覆盖项：

```bash
PAPERTRANS_PYTHON=/opt/conda/envs/paper2trans/bin/python ./scripts/dev.sh  # 指定解释器
PAPERTRANS_HOST=0.0.0.0 ./scripts/dev.sh    # 远程服务器，允许外部访问
PAPERTRANS_API_PORT=8010 PAPERTRANS_WEB_PORT=5180 ./scripts/dev.sh         # 换端口
PAPERTRANS_DEV_RELOAD=0 ./scripts/dev.sh    # 关掉后端热重载
```

后端日志写到 `logs/api.log`，前端输出同时存一份到 `logs/web.log`。
换 API 端口时脚本会自动把 `VITE_API_TARGET` 指过去，前端代理不用手改。

两点与直接 `npm run dev` 不同：

- **Vite 的 `r` / `q` 快捷键用不了**。脚本把前端放在独立进程组里跑，避免 `kill` 只打到
  shell、把 Vite 和 API 剩在后台；后台进程组读终端会被 `SIGTTIN` 挂起，所以 stdin
  接的是 `/dev/null`，Vite 因此不绑定快捷键。要停止请按 `Ctrl+C`，前后端会一起退出。
- 不用 `Ctrl+C` 而是 `kill <pid>` 也没问题：信号会立刻触发清理，把前端和 API 一起收掉，
  不会留下占端口的孤儿进程。

### 方式二：Windows 开发脚本

当前验证环境可以直接运行：

```powershell
.\scripts\dev.ps1
```

脚本会后台启动 API 和前端。如果 Python 路径不同，请先修改
`scripts/dev.ps1` 顶部的 `$python`，或使用下面的手动启动方式。

### 方式三：手动启动

终端一，启动后端：

```bash
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```

终端二，启动前端：

```bash
npm --prefix frontend run dev
```

启动后访问：

- 前端：<http://127.0.0.1:5173>
- API：<http://127.0.0.1:8000>
- OpenAPI：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/api/health>

## 快速使用

1. 打开 <http://127.0.0.1:5173>。
2. 选择输入方式：
   - URL：输入论文直链或 arXiv 页面。
   - 上传：选择本地 PDF。
   - 本机路径：输入后端所在机器可访问的 PDF 路径。
3. 搜索并选择目标语言。
4. 创建翻译任务。
5. 等待任务依次经过渲染、版面分析、OCR、翻译和汇总。
6. 在论文详情页切换原文、译文或并排阅读。
7. 在论文库中拖拽论文到自定义节点。
8. 完成后导出 Markdown 和图片资源。

首次运行通常最慢，主要时间用于加载模型和下载 PaddleX 缓存。后续运行会复用
已经完成的阶段。

## 任务状态

任务会显示以下状态：

- `queued`：等待处理。
- `downloading`：下载或解析论文 URL。
- `rendering`：PDF 转页面图片。
- `layout`：版面分析。
- `ocr`：小米 OCR 识别。
- `translating`：Hy-MT3 翻译。
- `assembling`：汇总 Markdown。
- `completed`：处理完成。
- `failed`：处理失败，可查看错误并重试。

如果服务在处理过程中重启，活动任务会回到队列。

## 环境变量

### 版面分析设备

默认使用 `gpu:0`：

```powershell
$env:PAPERTRANS_PP_DEVICE = "gpu:0"
```

只使用 CPU：

```powershell
$env:PAPERTRANS_PP_DEVICE = "cpu"
```

### 小米 OCR 设备

默认自动选择 CUDA：

```powershell
$env:PAPERTRANS_XIAOMI_DEVICE = "cuda"
```

使用 CPU：

```powershell
$env:PAPERTRANS_XIAOMI_DEVICE = "cpu"
```

### 小米 OCR 批大小

默认每批 12 个区域：

```powershell
$env:PAPERTRANS_XIAOMI_OCR_BATCH_SIZE = "12"
```

识别是按“整篇”组批的，不是按页：先把所有未识别过的区域挑出来，正文凑一批、
公式凑一批，再送进模型。一页正文通常只有七八个区域，若按页组批，每页都要
重新付一次视觉编码和前向的开销。同一批里的每行互不影响，批大小不改变识别结果
（实测第 1-12 页 79 个区域，批大小 4/8/12/16 结果完全一致）。

第 1-12 页的实测耗时：

| 批大小 | 模型调用次数 | 总耗时 | 每区域 |
| --- | --- | --- | --- |
| 4（旧默认） | 20 | 280 s | 3.5 s |
| 8 | 10 | 164 s | 2.1 s |
| 12（现值） | 7 | 123 s | 1.6 s |
| 16 | 5 | 112 s | 1.4 s |

显存不足时调小：

```powershell
$env:PAPERTRANS_XIAOMI_OCR_BATCH_SIZE = "2"
```

批次失败（显存不足或某一行异常）时，程序会自动回退到逐区域识别，已经识别完的
区域照常写进缓存；某一页失败也不会让前面认完的页白跑，重试时只补没做过的页。

### 翻译批量

翻译默认每 8 个文本块合成一批送进模型：

```powershell
$env:PAPERTRANS_TRANSLATE_BATCH = "8"
```

单块单独推理时，7B 模型的解码几乎完全卡在读取权重上，GPU 算力是空转的。把 8-12 个块
放进同一批，权重只读一遍，测下来单块耗时从 7.6 秒降到 1.1 秒左右。

显存紧张（例如和别的程序共用显卡）时可以调小：

```powershell
$env:PAPERTRANS_TRANSLATE_BATCH = "2"
```

某一批失败（显存不足或某一行异常）时会自动退回逐块翻译，已经完成的块仍会照常落库。

### 模型常驻

默认在每个任务结束后释放模型权重：任务完成（或失败）时，版面、OCR 和翻译模型的
显存都会还给驱动。Hy-MT3-7B 以 bf16 加载约占 15 GB，不释放的话空闲时也会一直占着。

如果更在意「连续处理多篇时不用反复加载」，可以让翻译模型常驻：

```powershell
$env:PAPERTRANS_KEEP_MODELS_LOADED = "1"
```

开启后翻译模型不会在任务间卸载，代价是空闲时显存不回收。版面分析和 OCR 模型不受
这个开关影响，它们在每个任务内仍会按时释放（OCR 释放后才有足够显存加载 7B 翻译模型）。

## 数据与缓存

SQLite 数据库：

```text
data/papertrans.db
```

每篇论文的运行数据：

```text
data/papers/<translation-id>/
```

缓存可以安全删除。删除论文目录后重新创建任务即可重新处理。不要只删除数据库
记录而保留目录，也不要手动修改缓存 JSON 中的版本键。

以下目录不会进入 Git：

- `data/`
- `frontend/node_modules/`
- `frontend/dist/`
- 模型目录

## 常见问题

### 页面打不开

检查两个地址：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

前端应运行在 `5173`，后端应运行在 `8000`。

### CUDA 显存不足

```powershell
$env:PAPERTRANS_XIAOMI_OCR_BATCH_SIZE = "1"
```

关闭占用 GPU 的其他程序后重新启动后端。仍无法运行时，可以临时使用 CPU：

```powershell
$env:PAPERTRANS_PP_DEVICE = "cpu"
$env:PAPERTRANS_XIAOMI_DEVICE = "cpu"
```

CPU 模式会明显变慢。

### 模型加载很慢

首次加载 `Hy-MT3-7B` 和 Xiaomi OCR 需要较长时间。平台一次只处理一个 GPU
翻译任务，请不要同时提交多篇长论文。

### 翻译失败后如何继续

打开失败论文并点击重试。已经完成的页面、OCR 和翻译块会被复用。

如果错误来自模型输出或输入文件，修复后再次重试即可。

### 页面中公式没有渲染

确认后端已经返回新的 `translated.md`，然后刷新浏览器。前端需要安装并加载
KaTeX 样式；正常情况下 `frontend/src/index.css` 会导入：

```css
@import "katex/dist/katex.min.css";
```

如果前端代码更新但页面没有变化，请重新运行：

```powershell
npm --prefix frontend run build
```

### URL 无法下载

平台支持公开 PDF 直链和 arXiv 页面。需要登录、禁止直接下载或返回 HTML 而不含
PDF 链接的地址可能失败。此时请先下载 PDF，再使用上传或本机路径。

## 测试

后端测试：

```powershell
python -m pytest backend/tests -v --basetemp backend/.pytest-tmp
```

前端检查：

```powershell
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run build
```

端到端测试：

```powershell
npm --prefix frontend run test:e2e
```

真实模型冒烟测试：

```powershell
python scripts\smoke_real_pipeline.py
```

## 项目结构

```text
backend/
  app/
    api/            HTTP API
    pipeline/
      pdf.py        渲染
      pp_structure.py  版面分析（调用 PaddleX worker）
      ocr.py        区域 OCR（Xiaomi-OCR-0）
      protect.py    占位符保护与还原
      translator.py 逐块翻译（Hy-MT3-7B）
      markdown.py   阅读顺序、跨页合并、公式去重与 Markdown 汇总
      runner.py     阶段编排与缓存
    services/       后台任务 worker
    models.py       SQLite 数据模型
  tests/

frontend/
  src/
    api/            API 客户端
    features/       论文库和阅读器
    pages/          页面
  tests/

data/               运行时数据，不进入 Git
assets/readme/      README 用图（界面截图、管线示意图）
scripts/            启动和冒烟测试脚本
docs/               设计与实施文档
```

## 当前边界

- 译文是重新排版的 Markdown，不复制原 PDF 的精确页面坐标。
- 图片和表格内容不翻译，表格保留为裁切图片。
- 单用户本地部署，不包含登录、权限或多租户隔离。
- GPU 任务串行执行。
- 模型识别和翻译质量仍取决于原始 PDF、OCR 和 Hy-MT3 的输出。
