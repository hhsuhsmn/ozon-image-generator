# Ozon 套图工作台 · TECH-001

本地 Python 项目。读取已部署的 1688 采集器输出，按 SKU 生成俄语商品图，并保留事实、参考分析、套图规划、图片和质检记录。

## 在 Windows PowerShell 启动

安装 Python 3.11 或以上。在文件资源管理器打开包含 `app.py` 和 `requirements.txt` 的项目目录，再在地址栏输入 `powershell` 并回车。

首次运行时安装依赖。

```powershell
python --version
python -m pip install -r requirements.txt
```

生成套图前，按下方 [API 配置](#api) 设置供应商。千问使用 `DASHSCOPE_API_KEY`。如果 Key 之前只填在 PyCharm 的运行配置里，可以把它填到项目的 `.env`，或设置为 Windows 用户环境变量后重新打开 PowerShell。

每次启动时运行以下命令。

```powershell
python app.py
```

程序会尝试自动打开浏览器，也可以手动访问 [Ozon Agent 工作台](http://127.0.0.1:8765/)。使用期间保持 PowerShell 窗口打开，按 `Ctrl+C` 停止服务。服务只监听本机。

左栏默认扫描 Windows 用户的 `Downloads`，自动更新列表。插件使用其他目录时，在「目录设置」填写实际地址。

## 生成套图

在左栏选真实商品，确认 SKU，点击「生成套图」。也可以先选「仅准备素材」，确认原图后在任务里点击「继续生成」。遇到缺少接口配置、SKU 独立图片或 CDN 下载失败，任务会暂停并保留已经产生的资料。多 SKU 商品的共用原图需在任务里人工核对后勾选。输出目录默认是项目里的 `runs/<商品ID>-<任务ID>/`。

如需继续 CDN 下载失败的任务，并且你有原图，可在任务目录添加 `asset-map.json`：键为采集 JSON 中的原图 URL，值为本地文件路径。重新继续即可。也可添加 `image-transcripts.json`，将已核对的原图 ID 对应到商品本体尺寸原文。包装字段不参与套图尺寸。货号标法、单位、量测对象或本体尺寸有疑问时，成图中应省略相应数字。

## API

复制 `.env.example` 为 `.env`，将 Key 保留在此文件。本地工作台只显示是否已配置。

可在启动进程的环境里设置供应商的 Key。在**同一个**终端运行 `python app.py --check-api`，程序会用实际配置发一次最小文本请求，输出是否成功。用 PyCharm 配置环境变量时，可把 `--check-api` 填到同一 Run Configuration 的参数栏。检查不会上传商品数据或显示 Key。

- 千问示例配置使用阿里云百炼北京共享端点和 `qwen3-vl-plus`，Key 填 `DASHSCOPE_API_KEY`。使用其他地域或业务空间时，将 `REASONING_ENDPOINT` 改为控制台给出的完整 Chat Completions 地址。参阅[百炼视觉接口说明](https://help.aliyun.com/zh/model-studio/qwen-vl-compatible-with-openai)。
- 也可以将 `REASONING_PROTOCOL` 设为 `responses`、`REASONING_ENDPOINT` 设为 `https://api.openai.com/v1/responses`，使用 `OPENAI_API_KEY` 和有权调用的视觉模型接入 OpenAI。
- 若提供的是兼容 Chat Completions 的网关，将 `REASONING_PROTOCOL` 改为 `chat_completions`，填网关完整端点、模型和 Key。若其 Responses 兼容入口不支持 JSON 模式，可在确认后设 `REASONING_JSON_MODE=0`。
- 可配置支持同步 multipart 的 Images Edits 接口及模型，在页面勾选「使用配置的生图 API 生成背景」。接口必须返回 `data[0].b64_json`。生成背景以商品原图为颜色参考；商品主体与俄语仍由程序合成。缺少图像接口时，可用原图排版，生成记录会标明实际方式。

## 导入参考套图

在「目录设置」中选择参考文件夹。每个产品一个子目录，按画册顺序用 `01.jpg`、`02.jpg` 排列；源链接放在同目录的 `source.txt`。支持 PNG、JPEG、WebP。一个文件夹也可直接放一整套图。

仓库已附带 10 套、79 张参考图，每套目录包含商品页来源和采集记录。Agent 会逐张分析，再综合主图、卖点、细节、尺寸、场景的分工，以及主体占比、构图、配色、俄语信息层级和尺寸标记。策略用于规划配色与图片布局，生成后会用成图做自动对比。参考目录为空时会记录缺失。正式提交前，需要对照实际看过的完整参考套图人工复核。

[本次 Ozon 参考分析](ozon-reference-review.md)记录了题包原链接、替代案例、逐图分工与设计应用。参考图和来源文件都一致时，后续任务会复用已有分析。

[79 张参考图视觉复盘](ozon-visual-study.md)记录了图卡规则。当前默认生成带高对比标题、规格牌和信息分区的商品信息图。细节图可从已定位的真实原图加放大窗。相同图源只有在裁切或尺寸注释提供新信息时才可复用。尺寸卡从已核实的文字提取数值。两轴数值相同且正面轮廓可定位时可绘制标线，其余产品使用规格排版。生成记录包含实际裁切、照片位置、图中文字、使用的事实 ID 和标线像素坐标。

## 链路与结果

| 阶段 | 运行产物 |
|---|---|
| 原图与 SKU 证据 | `00-collector.json`、`01-evidence.json`、`assets/` |
| 多模态事实及俄语文案 | `02-facts.json`，含出处、原文及拒绝记录 |
| 参考套图研究 | `02-reference-analysis.json` |
| 图卡分工与设计取舍 | `03-plan.json`，含缺失类型和原因 |
| 生成并保存图卡 | `gallery/*.jpg`、`04-generation.json` |
| 视觉核对与参考对比 | `05-review.json`、`run.json` |

主图、细节、卖点、功能、尺寸和场景按真实素材和事实生成。已完成视觉质检表示工作流跑完，报告里的问题仍需人工复核。套图默认 900 × 1200 JPEG。尺寸图呈现从证据核对的本体数据；当前不会替缺少标线的照片推测箭头端点。仓库保留参考分析和来源链接。请把要使用的参考图放入本地参考目录。

项目参考 [JLC GLOBAL 仓库](https://github.com/hhsuhsmn/jlc-global-ozon-auto-listing) 的分阶段执行和单商品产物组织。这里独立实现了从采集收件箱到套图质检的流程。正式验收范围按题包 TECH-001 执行。
