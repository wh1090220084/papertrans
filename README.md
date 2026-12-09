# PaperTrans

PaperTrans 是一个面向学术论文的本地翻译工作台。它可以接收论文链接、PDF
上传或服务器本机 PDF 路径，使用本地模型完成版面分析、OCR 和翻译，最终生成
可阅读、可继续编辑、可导出的 Markdown 译文。

平台优先考虑本地部署和可恢复处理：PDF 渲染、版面分析、OCR 和翻译结果都会
按阶段保存。失败重试时不会从头重做所有任务。

![论文库与新建任务](assets/readme/library.png)

左侧是自定义节点，可以按课题把论文归类；中间是任务列表和新建任务面板，支持
论文链接、上传 PDF、服务器本机路径三种输入，目标语言可在 Hy-MT3 支持的 102
种语言里搜索。列表里的徽章标出任务状态，排队时会写明排在第几位；左下角是
`模型接口` 入口，新建任务面板里那个胶囊可以顺带生成总结。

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
- 行间公式单独识别为 LaTeX，右侧的公式编号会并进同一块，输出为 `\tag{n}`。
- 行内公式（`$x_i$` 这种）留在正文块里，跟着句子一起 OCR，不再单独成行。

### 和旧版 plus-L 的差别

上一版用的 PP-DocLayout_plus-L 会把一个行间公式切成好几块：公式主体一块，右侧
编号没人管，正文里的行内片段又各算一块。V4 把公式和编号合成一块，行内公式不再
单独成块：

![PP-DocLayout_plus-L 与 PP-DocLayoutV4 的检测对比](assets/readme/layout-compare.png)

同一篇 46 页论文，区域数 456 → 401，重复输出的段落从 108 降到 2。公式块总数不变，
但每块都是完整公式（含 `\tag{n}`），不会出现「公式在上一块、编号在下一块」。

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
和论文里的编号保持一致（下图为「译文」模式，右上角可以切换总结、并排、原文、译文）：

![译文阅读界面](assets/readme/reader.png)

## 处理流程

![处理管线](assets/readme/pipeline.png)

<!-- 管线图源文件：assets/readme/pipeline.svg，改完重新导出 pipeline.png 即可 -->

| 阶段 | 做什么 | 产物 |
| --- | --- | --- |
| 输入 | 链接直下、上传 PDF，或读取服务器本机路径；校验后落到论文目录 | `source.pdf` |
| 页面渲染 | PDF 拆成逐页 PNG，后续识别都在图片上完成 | `rendered/page-0001.png` |
| 版面分析 | PP-DocLayoutV4 标出 25 类区域（正文、标题、图片、表格、行间公式等），并给出阅读顺序 | `analysis/layout.json` |
| 区域 OCR | Xiaomi-OCR-0 按整篇组批识别，公式直接输出 LaTeX | `analysis/ocr/page-0001.json` |
| 占位符保护 | 公式、引用编号、URL、DOI、代码标识符和术语表里的词先换成占位标记 | 内存中的块文本 |
| 逐块翻译 | Hy-MT3-7B 按块翻译，块级结果即时落库 | `translation_blocks` 表 |
| 汇总排版 | 左栏→右栏排序、跨页续写合并、公式去重、标题规范化 | `translated.md` + `assets/` |
| 阅读与导出 | 总结/原文/译文/并排四种模式；导出 Markdown 与图片资源 | 浏览器 / 下载 |

每个阶段都会落盘，缓存键由源 PDF 指纹、渲染参数、版面/OCR 版本和页面内容
共同决定：命中就跳过，只有缺失或版本变化的阶段才会重算。服务重启时，未完成
的任务会自动回到队列；多篇任务按创建顺序排队执行。

## 几个容易踩坑的处理

论文 PDF 有几类“看起来没问题、翻出来却是错的”情况，平台里做了针对性处理：

- **双栏顺序**：优先采用 PP-DocLayoutV4 预测的阅读顺序；模型不提供顺序时，退回
  “按栏切分再按纵坐标排序”，横跨两栏的图片/表格按位置插入，避免右栏内容被插到
  左栏句子中间。
- **跨页续写**：上一页结尾没有句号、下一页以连字符或小写字母开头时合并成一个
  段落，因此 `con-` + `struction` 这类断词只翻译一次。夹在中间的单行间公式不会
  被跳过：只有相邻段落才合并，公式留在原来的位置。同一页上的两段中文保持独立，
  作者行不会被粘到摘要上。
- **行内公式去重**：PP-DocLayoutV4 会把段落里的行内公式留在正文块内，不再单独
  成块；早期模型（PP-DocLayout_plus-L）切出来的行内公式块仍由汇总阶段兜底丢弃——
  判据是“内容已经在相邻段落里出现过”，并容忍 OCR 噪声（如 `\dot{A}P` vs `AP`）。
- **占位符保护**：不可翻译的片段先替换成 `[[PT_<nonce>_0000]]`；译文里占位符
  数量不对会直接报错重试，而不是悄悄丢公式。
- **术语一致**：标题和正文是分开翻译的，同一个词可能出来两种译法（`Training`
  在标题里成了「培训」、正文却是「训练」）。术语表里的词在翻译前先换成占位符，
  还原时写回固定译法，模型没有挑选的余地。
- **表格与图片**：只裁图不重排，保证图表内容和原文像素一致。

## 术语表

内置一份中文术语表（`backend/app/pipeline/glossary.py` 的 `DEFAULT_TERMS`），默认 35 个词，
覆盖训练、推理、评估、蒸馏这类容易前后不一致的高频词，默认就对中文目标生效。单个
术语按整词匹配、忽略大小写、支持规则复数，长词优先（`supervised fine-tuning`
不会被 `fine-tuning` 抢先匹配）；公式、URL 和裸 LaTeX 命令里的词不会被改动。

需要补充自己的术语时，在项目根目录放 `data/glossary.json`：

```json
{
  "zh": {
    "retrieval-augmented generation": "检索增强生成",
    "token": "词元"
  }
}
```

同名条目覆盖内置译法，其余内置词继续生效。也可以把文件放到别处，用
`PAPERTRANS_GLOSSARY=/path/to/glossary.json` 指定。文件按语言代码分组，只有目标
语言在这里有词条时才会锁定（译成越南语时中文术语表不参与）。

改动术语表后重新处理同一篇论文，正文里缺了固定译法的旧译文块会自动重译，
不需要清缓存。

## 功能概览

- 支持论文 URL、PDF 上传和服务器本机路径三种输入方式。
- 支持 Hy-MT3 的全部 102 种目标语言，可按中文名、英文名或语言代码搜索。
- 使用 PP-DocLayoutV4 分析标题、段落、图片、表格和公式区域，并使用模型自带的阅读顺序。
- 使用 Xiaomi-OCR-0 识别文字和公式，按整篇跨页组批识别。
- 使用 Hy-MT3-7B 进行逐块翻译，术语表中的词固定译法，标题与正文保持一致。
- 保留图片、表格、引用编号、URL、DOI、代码标识符和公式。
- 支持总结、并排、原文、译文四种阅读模式；总结按论文章节逐节生成，可点页码跳到原文。
- 支持自定义节点、拖拽归类和 Markdown 资源导出。
- 多篇论文自动排队，同一时刻只处理一篇，排队中的任务可以随时取消。
- 保存每个处理阶段，支持失败重试和缓存复用。
- 左下角 `模型接口` 可以配置总结所用的大模型接口，支持测试连接和拉取模型列表。

## 论文总结（导读）

译文生成后，阅读页多了一个 `总结` 模式：按论文章节逐节生成一份中文导读，开头一段总述，
每节附一句原文引用和页码，结尾折叠一份 30 秒 / 3 分钟的讲稿。它不是论文摘要——目标是读完之后
能把这篇论文讲清楚，而不是判断它值不值得读。

功能默认关闭。没有配置之前，不会有任何请求发出，论文正文也不会离开本机。

### 配置模型接口

左下角固定的 `模型接口` 按钮进入配置页，每个页面都能到达。页面里有：

- **接口地址**：OpenAI 兼容的 chat-completions 地址，带不带 `/v1` 都行。
- **密钥**：只保存在本机 `data/papertrans.db`，接口不会把它回传，页面上只显示末四位；
  留空保存表示沿用已保存的密钥，另有「清除密钥」。
- **模型**：可以直接填，也可以点「拉取列表」取接口返回的模型名做候选。
- **思考强度**：默认低。写导读不需要深度推理，调高会更慢更贵，还可能把输出额度耗在思考上。
- **测试连接**：发一次极小的请求并报出耗时和回复。配错在这一步就能发现，不用等生成到一半失败。

![模型接口配置页](assets/readme/model-api.png)

保存即生效，不用重启服务。界面保存的值**按字段**覆盖环境变量，清空某一项就回落到环境变量。

### 两个入口

新建任务时，`开始翻译` 上方有一个 `同时生成总结` 胶囊标签：接口没配置时它是灰的、点了没反应，
旁边一行小字直通配置页；配置之后可以点开（底色变青），这篇译文完成后会自动接着生成总结。
默认不开——生成总结会真实花钱，所以是一件需要你主动点的事。

已经翻译好的论文，进阅读页切到 `总结` 再点「生成总结」。发送前会列出分节、预计调用次数
和将使用的接口。

### 在阅读页里

左侧是分节目的，最上面是总述，每节末尾有一句逐字引文和页码范围；点页码会切回并排模式并跳到那一页。
末尾折叠着 30 秒和 3 分钟两版讲稿。每节都可以只重新生成那一节，重跑后会连带重写总述。

### 篇幅与保真

篇幅按正文长度算，不是固定字数：约 0.13 个汉字对应一个正文字符，下限 1500 字、上限 6000 字。
一篇 3.5 万字的正文大约 9 次调用。每节的导读独立写进 `overview_sections` 表
（和译文块一样逐块落库），某一节失败只会重生成那一节，不会重跑整篇，也不会影响译文和原文。

为了避免一本正经地编：导读里出现的数字必须在那一节的原文里找得到，找不到会就地标成
`[数字待核对]`；每节的引文会回查原文，查不到会标 `引文未核验`；期刊和年份只从首页文本取，
取不到写「原文未标注」，不让模型凭记忆补。术语表里的词会作为固定译法注入，保证导读和译文用词一致。

产物是 `overview.md`，导出 zip 里会和 `translated.md`、`assets/` 一起带上，脱离本应用也能读。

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
  overview.md          ← 生成过总结才有
  overview.json
  pipeline.log         ← 这个任务的处理记录
```

### 每个任务的日志

每个任务在自己目录下留一份 `pipeline.log`，按阶段记录开始/结束、耗时和显存，最后附一段汇总：

```text
09:29:38 # PaperTrans task log
09:29:38 task b5f764a4-8d14-415a-8308-9bae1cc23652
09:29:38 stage=rendering start vram alloc=0.0G reserved=0.0G free=22.8G
09:29:38 stage=rendering done 4.2s vram alloc=0.0G reserved=0.0G free=22.8G
09:29:38 pages=71
09:29:43 stage=layout start vram alloc=0.0G reserved=0.0G free=22.8G
09:30:10 stage=layout done 26.7s vram alloc=0.0G reserved=0.0G free=22.8G
09:30:10 regions=402
09:30:10 stage=ocr start vram alloc=0.0G reserved=0.0G free=22.8G
09:31:02 ocr 10/71 pages vram alloc=1.9G reserved=2.1G free=20.6G
...
09:52:11 stage=ocr done 21m01s vram alloc=0.0G reserved=0.0G free=22.8G
09:52:11 stage=translating start vram alloc=0.0G reserved=0.0G free=22.8G
09:52:20 batch 1: 4 blocks 8.9s vram alloc=16.4G reserved=16.9G free=5.9G
...
10:11:33 stage=translating done 19m22s vram alloc=16.4G reserved=16.9G free=5.9G
10:11:33 stage=assembling start ...
10:11:35 markdown=182340 chars

# summary
total 41m57s
  rendering         4.2s  peak_alloc=0.0G  min_free=22.8G
  layout           26.7s  peak_alloc=0.0G  min_free=22.8G
  ocr             21m01s  peak_alloc=2.1G  min_free=20.6G
  translating     19m22s  peak_alloc=16.9G  min_free=5.9G
  assembling        2.1s  peak_alloc=16.4G  min_free=5.9G
```

它和 `logs/api.log` 的分工：`api.log` 是全局流水（哪个任务在跑、报了什么错），
`pipeline.log` 是单篇档案（这篇花了多久、哪个阶段吃显存、死在哪一行）。任务失败时
traceback 会完整写进这个文件，所以排查「这篇为什么失败」不需要再翻终端输出。

日志跟着论文目录走，删除任务时一并清理。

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

版面分析使用 PaddleX 的 PP-DocLayoutV4（PaddleX 3.8 起提供，约 135 MB）。首次运行
会自动下载到本机 PaddleX 缓存，通常位于：

```text
C:\Users\<user>\.paddlex\official_models
```

如果模型没能下载下来，启动时会直接报 `PP-DocLayoutV4` 相关的错误，可以在能联网的
机器上下载后把整个 `PP-DocLayoutV4` 目录拷贝到上面的路径。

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

无论用哪种方式启动，后端日志都会写到 `logs/api.log`（8 MB 轮转，保留 3 份），不需要自己重定向。
启动前想覆盖默认值时，先设环境变量再起进程，例如：

```powershell
$env:PAPERTRANS_XIAOMI_OCR_BATCH_SIZE = "12"
$env:PAPERTRANS_TRANSLATE_BATCH = "4"
$env:PAPERTRANS_TRANSLATE_MAX_TOKENS = "2048"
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
4. （可选）如果已经配置过模型接口，点开 `开始翻译` 上方的 `同时生成总结` 胶囊，
   译文完成后会自动接着生成导读。
5. 创建翻译任务。
6. 等待任务依次经过渲染、版面分析、OCR、翻译和汇总。若已有任务在跑，新任务会
   排在后面，状态标签显示它的位置。
7. 在论文详情页切换总结、原文、译文或并排阅读。
8. 在论文库中拖拽论文到自定义节点。
9. 完成后导出 Markdown 和图片资源（生成过总结的话，`overview.md` 一并打包）。

首次运行通常最慢，主要时间用于加载模型和下载 PaddleX 缓存。后续运行会复用
已经完成的阶段。

## 任务状态

任务会显示以下状态：

- `queued`：排队等待前面的任务结束。
- `downloading`：下载或解析论文 URL。
- `rendering`：PDF 转页面图片。
- `layout`：版面分析。
- `ocr`：小米 OCR 识别。
- `translating`：Hy-MT3 翻译。
- `assembling`：汇总 Markdown。
- `completed`：处理完成。
- `failed`：处理失败，可查看错误并重试。

进度百分比按**整篇工作量**推进，不是当前阶段内部的进度：渲染 5–8%、版面 8–14%、OCR 14–60%、
翻译 60–95%、收尾 95–99%。OCR 占的是实际耗时的大头，所以它的 70/71 页对应 58% 左右，
而不是「才三分之一」。翻译阶段每完成一个块就更新一次，20 分钟不动才算异常。

如果服务在处理过程中重启，活动任务会回到队列。

## 任务排队

![多篇论文按创建顺序排队](assets/readme/queue.png)

翻译管线同时只跑一个任务（版面、OCR 和翻译模型要独占显存），所以新建的任务不会
与正在跑的任务抢资源，而是按创建时间排队：

- 队列按 `created_at` 升序取任务，先创建的先执行。
- 只有当前任务结束（完成或失败）后，下一个任务才会从 `queued` 进入 `rendering`。
- 论文库和详情页的状态标签会显示「排队中 · 第 N 位」，位置随前面的任务完成而前进。
- 「只有一个任务在跑」由数据库层的条件更新保证，即使开了多个后端进程也不会并行。
- `GET /api/translations/queue` 返回当前运行中的任务和完整等待列表。
- 排队中的任务可以直接删除（取消排队），论文目录里的 PDF 和缓存会一并清理。取消和
  worker 认领是原子的：如果任务刚好开始执行，取消会返回 409，此时需要等它结束或失败
  后再删。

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

### 版面模型

默认 `PP-DocLayoutV4`：

```powershell
$env:PAPERTRANS_LAYOUT_MODEL = "PP-DocLayoutV4"
```

换回旧模型做对比时可以指定 `PP-DocLayout_plus-L`，但要同时清掉 `analysis/layout.json`，
否则会直接命中旧缓存：

```powershell
$env:PAPERTRANS_LAYOUT_MODEL = "PP-DocLayout_plus-L"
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

真正吃显存的不是批大小，而是**单批最多生成多少 token**。默认 2048：

```powershell
$env:PAPERTRANS_TRANSLATE_MAX_TOKENS = "2048"
```

KV 缓存随生成长度线性增长：一批 4 行、每行 4096 token 时大约要 7–8 GB，24 GB 的卡只剩 1 GB
余量，驱动就开始把显存页换到内存，速度掉到原来的几分之一。一个 700 字符的段落译成中文
大约 1000 token，2048 已经够用。

另外，transformers 5.x 默认会在第一次前向时从 HuggingFace Hub 拉预编译 kernel，并联网校验
发布者可信度。没有 token 或断网时这一步会失败，每个批次都要等一分钟再报错。平台默认把它关掉
（`USE_HUB_KERNELS=NO`），走纯 PyTorch 实现。

### 模型常驻

默认在每个任务结束后释放模型权重：任务完成（或失败）时，版面、OCR 和翻译模型的
显存都会还给驱动。Hy-MT3-7B 以 bf16 加载约占 15 GB，不释放的话空闲时也会一直占着。

如果更在意「连续处理多篇时不用反复加载」，可以让翻译模型常驻：

```powershell
$env:PAPERTRANS_KEEP_MODELS_LOADED = "1"
```

开启后翻译模型不会在任务间卸载，代价是空闲时显存不回收。版面分析和 OCR 模型不受
这个开关影响，它们在每个任务内仍会按时释放（OCR 释放后才有足够显存加载 7B 翻译模型）。

### 论文总结（可选）

总结功能默认关闭。日常用它自己的配置页（左下角 `模型接口`）就够了，环境变量只是给部署场景
留的后备默认值，界面里保存的值会按字段覆盖它们：

```powershell
$env:PAPERTRANS_OVERVIEW_BACKEND = "api"
$env:PAPERTRANS_OVERVIEW_API_BASE = "https://api.deepseek.com"
$env:PAPERTRANS_OVERVIEW_API_KEY = "sk-..."
$env:PAPERTRANS_OVERVIEW_MODEL = "deepseek-flash"
```

还有两个可调项：

```powershell
# 推理模型的思考强度，默认 low；调高会更慢更贵
$env:PAPERTRANS_OVERVIEW_REASONING_EFFORT = "low"

# 送进导读的单篇原文上限（字符），默认 120000
$env:PAPERTRANS_OVERVIEW_MAX_CHARS = "120000"
```

注意：密钥一旦在配置页保存，就会以明文写进 `data/papertrans.db`，这台机器上的其他程序读得到。
不想落盘就只用环境变量，不要在页面上保存。

### 卡死自动重启

模型调用没有可中断的超时：一旦某个 CUDA kernel 挂住，整个进程都会跟着卡死，单并发队列也就永久停住。
现在 worker 带一个看门狗：**20 分钟没有任何进度就判定为卡死**，写一条 CRITICAL 日志后退出进程，
由外部（`scripts/dev.sh`、`--reload` 或你的终端）重新拉起，磁盘上的缓存让重启接着跑而不是重来。

```powershell
# 默认 20 分钟；设为 0 关闭看门狗
$env:PAPERTRANS_STALL_TIMEOUT_MINUTES = "20"
```

想区分「慢」和「卡」不用等这么久：进度条现在按整篇工作量推进（OCR 占总量的 14–60%，翻译占 60–95%），
并且每完成一块就更新一次，20 分钟不动就是真的不动了。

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
翻译任务，同时提交多篇会自动排队，不需要等前一篇结束再提交。

### 新任务一直显示排队中

先确认是否有别的任务停在 `rendering`、`ocr` 或 `translating`：同一时刻只跑一篇，
它结束后排在第一位的那篇才会开始。如果队列前面没有活动任务、位置却一直不动，
通常是服务在处理过程中异常退出过，重启服务后活动任务会回到队列重新开始。

### 翻译失败后如何继续

打开失败论文并点击重试。已经完成的页面、OCR 和翻译块会被复用。

有一类错误**不会自动重试**：源文件下载失败、PDF 无法解析、模型目录缺失。这些再跑一遍结果
不会变，所以队列会直接把它标成失败。先修源头（换链接、换文件、补齐模型目录）再点重试。

模型输出异常、显存不足这类会先自动重试一次，失败后再交由你手动重试。

### 翻译很慢，或者看起来不动了

先看进度条有没有在动。百分比现在每完成一个块就更新，20 分钟不动才可能是真的卡住。

要确认真实情况，先看这篇自己的日志（`data/papers/<任务 id>/pipeline.log`），它按阶段记了耗时和显存：

```powershell
Get-Content data\papers\<任务 id>\pipeline.log -Tail 20
```

再看全局的 `logs/api.log`：

关注三种行：

- `translating <id>: 512/872 text blocks pending` — 数字在减小就说明在跑
- `[vram] translate batch 24 (4 blocks) allocated=..G free=..G` — `free` 只剩 1 GB 左右时，
  驱动开始把显存页换到内存，速度会掉到几分之一，把批大小或 `MAX_TOKENS` 调小
- `loading / releasing translation weights` — 一个任务应该各出现一次。反复出现说明任务在重启

如果 20 分钟完全没有进度，看门狗会判定为卡死并退出进程（见「卡死自动重启」），重启后从缓存接着跑。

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
    api/            HTTP API（translations / nodes / languages / overview）
    core/           配置（Settings、总结接口的 OverviewSettings）
    pipeline/
      pdf.py        渲染
      pp_structure.py  版面分析（调用 PaddleX worker）
      ocr.py        区域 OCR（Xiaomi-OCR-0）
      protect.py    占位符保护与还原
      glossary.py   术语表与术语锁定
      translator.py 逐块翻译（Hy-MT3-7B）
      markdown.py   阅读顺序、跨页合并、公式去重与 Markdown 汇总
      runner.py     阶段编排与缓存
      overview.py   总结的分节、字数预算、提示词与保真校验
      overview_model.py  模型传输层（OpenAI 兼容适配器）
      overview_writer.py 组装 overview.md / overview.json
    services/
      worker.py     后台任务循环、阶段回写与失败重试
      queue.py      单并发队列（活动任务判定、排队位置）
      overview.py   总结编排（逐节落库、断点续跑）
      app_settings.py  界面保存的配置（按字段覆盖环境变量）
    models.py       SQLite 数据模型
  tests/

frontend/
  src/
    api/            API 客户端
    features/       论文库和阅读器（含总结阅读页）
    pages/          页面（论文库、阅读页、模型接口配置）
  tests/

data/               运行时数据，不进入 Git
assets/readme/      README 用图（界面截图、管线与排队示意图，源文件为同名 .svg）
scripts/            启动和冒烟测试脚本
docs/               设计与实施文档
```

## 当前边界

- 译文是重新排版的 Markdown，不复制原 PDF 的精确页面坐标。
- 图片和表格内容不翻译，表格保留为裁切图片。
- 单用户本地部署，不包含登录、权限或多租户隔离。
- GPU 任务串行执行：多篇论文按创建顺序排队，位置显示在状态标签上。
- 排队中的任务可以取消；已经开始执行的只能等它结束或失败后再删除。
- 模型识别和翻译质量仍取决于原始 PDF、OCR 和 Hy-MT3 的输出。
- 总结依赖外部大模型接口，离线环境除非自建 OpenAI 兼容服务，否则用不了；翻译本身完全在本机。
- 页码定位靠 OCR 文本匹配，个别章节的起止页可能偏一页；找不到时不显示页码，也不猜。
