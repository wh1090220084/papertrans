# PaperTrans

PaperTrans 是一个面向学术论文的本地翻译工作台。它可以接收论文链接、PDF
上传或服务器本机 PDF 路径，使用本地模型完成版面分析、OCR 和翻译，最终生成
可阅读、可继续编辑、可导出的 Markdown 译文。

平台优先考虑本地部署和可恢复处理：PDF 渲染、版面分析、OCR 和翻译结果都会
按阶段保存。失败重试时不会从头重做所有任务。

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

## 处理流程

```text
URL / 上传 / 本机路径
          |
          v
      保存 source.pdf
          |
          v
      PDF 转页面图片
          |
          v
      PP-StructureV3
       版面区域分析
          |
          v
      Xiaomi-OCR-0
   文字与公式逐页识别
          |
          v
  保护公式、引用、URL、DOI
          |
          v
       Hy-MT3-7B
        逐块翻译
          |
          v
  规范化 Markdown 并汇总
          |
          v
   阅读、重试、导出
```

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
- 行间公式使用 `$$...$$`。
- 图片和表格保存为原始裁切图片。
- 引用编号、URL、DOI 和代码标识符在翻译后恢复。
- LaTeX 的 `\textbf`、`\section`、`\text` 和裸 `align*` 等 OCR 包装会在汇总
  阶段转换为 Markdown。
- 含多个 URL 的脚注环境会转换为 Markdown 有序列表。

前端使用 `react-markdown`、`remark-math`、`rehype-katex` 和 KaTeX 渲染公式。

## 环境要求

推荐环境：

- Windows
- Python 3.12
- Node.js 20 或更高版本
- NVIDIA GPU
- 建议 24 GB 显存

已验证的本地 Python 环境：

```text
C:\Users\wh109\.conda\envs\paper2trans\python.exe
```

其他机器可以使用自己的虚拟环境或 Conda 环境，但 Python 版本需要为 3.12。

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

### 方式一：使用开发脚本

当前验证环境可以直接运行：

```powershell
.\scripts\dev.ps1
```

脚本会后台启动 API 和前端。如果 Python 路径不同，请先修改
`scripts/dev.ps1` 顶部的 `$python`，或使用下面的手动启动方式。

### 方式二：手动启动

终端一，启动后端：

```powershell
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```

终端二，启动前端：

```powershell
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

默认每次处理 4 个文本区域：

```powershell
$env:PAPERTRANS_XIAOMI_OCR_BATCH_SIZE = "4"
```

显存不足时设置为 `1`：

```powershell
$env:PAPERTRANS_XIAOMI_OCR_BATCH_SIZE = "1"
```

批次失败时，程序会自动回退到逐区域识别。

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
    pipeline/       PDF、版面、OCR、翻译和 Markdown 汇总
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
scripts/            启动和冒烟测试脚本
docs/               设计与实施文档
```

## 当前边界

- 译文是重新排版的 Markdown，不复制原 PDF 的精确页面坐标。
- 图片和表格内容不翻译，表格保留为裁切图片。
- 单用户本地部署，不包含登录、权限或多租户隔离。
- GPU 任务串行执行。
- 模型识别和翻译质量仍取决于原始 PDF、OCR 和 Hy-MT3 的输出。
