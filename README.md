# EchoLingo

> 本地优先的英中实时同声传译舱。系统声音进，双语字幕出；默认不联网，音频不出机器。

`Windows 10/11` · `Python 3.12` · `CPU-only` · `faster-whisper` · `NLLB-200` · `Tkinter/ttk` · `SQLite`

**EchoLingo** 是仓库名与项目名；应用里的界面品牌是 **ECHO / ECHO COCKPIT**。内部 Python 包为 `translate_app`，命令行入口为 `translate`。

![ECHO COCKPIT 实时字幕界面](docs/images/echo-cockpit-live.jpg)

<p align="center"><sub>ECHO COCKPIT 界面预览。截图中的字幕为演示注入内容，延迟数值仅用于展示，不是真实音频的转写结果。</sub></p>

## 一分钟了解

| 问题 | 答案 |
| --- | --- |
| 它是什么 | Windows 上的本地英中实时字幕 / 同传舱 |
| 需要联网吗 | 默认不需要；只有下载模型或主动启用云端 provider 时需要 |
| 需要 GPU 吗 | 不需要；CPU int8 推理，建议 16 GB 内存 |
| 延迟多少 | 约 1.5–3 秒的字幕级延迟，不是 <500 ms 的会议级同传 |
| 支持什么语言 | 当前固定英→简中；换语言对需要同时更换 ASR 与 NLLB 语言配置 |
| 会保存音频吗 | 不会；音频只在内存中处理，保存的是文本字幕 |
| 能导出什么 | SRT 字幕 + Markdown 双语转写 |
| 适合谁 | 听英文课、看英文长视频、需要本地隐私与双语字幕的人 |

## 为什么是 EchoLingo

大多数翻译工具默认把音频送到云端。EchoLingo 反过来：先把整条链路放在本机，能离线就离线；只有你明确把 provider 改成云端时，音频或文本才会离开机器。

它不是“输入一句话、返回一句翻译”的对话框，而是一套完整的同传驾驶舱：

- **从声卡直接取音**：系统回环或麦克风，不需要虚拟声卡。
- **先切句再识别**：能量 VAD 带自适应噪声底、预卷和最长 8 秒限制，避免把整段音频硬塞给模型。
- **本地识别 + 本地翻译**：`faster-whisper small.en` int8 + `NLLB-200 distilled 600M` int8，CPU 可跑。
- **双视图输出**：ECHO COCKPIT 主界面 + 置顶、半透明、可点击穿透的悬浮字幕层。
- **可回看、可导出**：当前会话进 LOG，SQLite 持续记录，SRT / Markdown 一键导出。
- **为长课设计**：有界队列、积压丢弃提示、最小化停帧、空载低 CPU。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 双输入源 | 系统声音回环 / 麦克风；设备列表可刷新，默认匹配默认扬声器回环 |
| 本地 ASR | `Systran/faster-whisper-small.en`，CTranslate2 int8，CPU 推理 |
| 本地翻译 | `JustFrederik/nllb-200-distilled-600M-ct2-int8`，英→简中 |
| 能量 VAD | 自适应噪声底、300 ms 预卷、300 ms 尾静音、0.4–8 s 分段 |
| ECHO COCKPIT | 三栏舞台、实时波形 / 轨道环、遥测侧栏、底部控制坞、状态栏 |
| Focus Mode | 隐藏左右栏与控制坞，只留字幕舞台；`Esc` 退出 |
| 悬浮字幕 | 置顶、88% 透明度、点击穿透、不抢焦点，显示 EN / 中文 / 延迟 / 状态 |
| 历史与导出 | 当前会话 LOG、SQLite 持久化、SRT + Markdown |
| 术语表 | 本地 NLLB 用占位符保护术语；云端翻译带最近 3 条上下文 |
| 可选云端 | OpenAI-compatible `/audio/transcriptions` 与 `/chat/completions` |
| 全局快捷键 | `Ctrl+Alt+S` 开始 / 停止，`Ctrl+Alt+H` 显示 / 隐藏字幕，`Ctrl+Alt+Q` 退出 |

## 系统架构

```mermaid
flowchart LR
    A["系统回环 / 麦克风"] --> B["16 kHz 单声道 PCM"]
    B --> C["能量 VAD<br/>自适应噪声底 · 预卷 · 0.4–8 s 分段"]
    C --> D["faster-whisper<br/>small.en · int8"]
    D --> E["NLLB-200<br/>distilled 600M · int8"]
    E --> F["双语 Caption"]
    F --> G["ECHO COCKPIT"]
    F --> H["置顶悬浮层"]
    F --> I["SQLite / SRT / Markdown"]
    D -. "可选" .-> J["OpenAI-compatible ASR"]
    E -. "可选" .-> K["OpenAI-compatible MT"]
```

### 线程模型

- **UI 线程**：Tkinter 主循环；每 50 ms 轮询一次事件队列，单次最多处理 32 条，避免 UI 被字幕洪峰卡死。
- **Bootstrap 线程**：加载 Whisper 与 NLLB 模型，加载完成后启动采集与推理线程。
- **采集线程**：`soundcard` 以 30 ms 块读取音频，能量 VAD 切句后放入有界队列。
- **推理线程**：按队列顺序做 ASR → 翻译 → 生成 `Caption`，回调给 UI。
- **有界队列**：最多 8 段；积压时丢弃最旧一段并在状态栏提示“处理积压，已丢弃一段音频”，不让延迟无限增长。
- **动画循环**：单 `after` 循环；实时 33 ms（约 30 fps）、空载 100 ms（约 10 fps）；窗口最小化 / 不可见时取消调度，恢复时重启。

## 快速开始

### 环境要求

| 项 | 要求 |
| --- | --- |
| 系统 | Windows 10/11 x64 |
| Python | 3.12 |
| 内存 | 建议 16 GB 及以上；8 GB 未验证，可能较紧 |
| 磁盘 | 模型约 1.1 GB，另预留约 1–2 GB 给虚拟环境与依赖 |
| GPU | 不需要；默认 CPU int8 |

### 安装

```powershell
git clone https://github.com/CommitByRyan/EchoLingo.git
cd EchoLingo

uv venv .venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -e ".[dev]"
```

没有 `uv` 时，用标准库虚拟环境：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e ".[dev]"
```

### 下载模型

```powershell
python scripts/download_models.py
```

默认下载约 1.1 GB：

- `Systran/faster-whisper-small.en`：约 464 MiB
- `JustFrederik/nllb-200-distilled-600M-ct2-int8`：约 617 MiB

Hugging Face 访问慢时：

```powershell
$env:HF_ENDPOINT = "https://hf-mirror.com"
python scripts/download_models.py
```

### 启动

```powershell
python -m translate_app
# 或者
.\run.ps1
```

首次启动会从 `config.example.json` 生成 `config.json`，并创建 `work/` 与 `outputs/`。

### 命令行自检

```powershell
# 列出系统回环与麦克风设备
python -m translate_app --list-devices

# 离线跑一个 WAV 文件，导出 SRT + Markdown
python -m translate_app --file .\work\sample.wav --output .\outputs\sample
```

`--file` 会自动把任意采样率 / 声道数的 WAV 重采样为 16 kHz 单声道。

## 使用

### 选择输入

底部控制坞的下拉框列出两类设备：

- `[系统]`：声卡回环，抓取正在播放的课程、会议或视频声音。
- `[麦克风]`：物理麦克风输入。

默认优先选择与默认扬声器同名的回环设备；没有匹配项时取第一个回环设备。点“刷新”可重新枚举。

### 开始与停止

- 点“▶ 开始字幕”，或按 `Ctrl+Alt+S`。
- 首次开始会先加载本地模型，状态栏依次显示“加载本地 Whisper 模型…”“加载本地 NLLB 翻译模型…”“正在监听”。
- 再点一次“■ 停止字幕”或按 `Ctrl+Alt+S` 停止；模型会释放，设备下拉框恢复可用。

### ECHO COCKPIT

![ECHO COCKPIT 待机界面](docs/images/echo-cockpit-standby.jpg)

主界面由五块组成：

- **顶栏**：品牌、会话状态、provider 标识、Focus Mode。
- **左栏**：`LIVE` 舞台、`LOG` 本次记录、`CFG` 打开配置文件、`FM` Focus Mode。
- **中央舞台**：轨道环、字幕活动波形、上一句英文 ghost、当前英文、超大中文。
- **右栏遥测**：时长、字幕条数、字幕活动、延迟、输入设备、全局快捷键、输出文件。
- **底部控制坞**：设备选择、开始 / 停止、显示 / 隐藏字幕、导出、配置、字号 A- / A+、退出。

### Focus Mode

![Focus Mode](docs/images/echo-cockpit-focus.jpg)

Focus Mode 会隐藏左右栏和底部控制坞，只保留舞台与状态栏；适合投影或录屏。按 `Esc` 或再次点“EXIT FOCUS (ESC)”退出。

### 响应式布局

| 窗口宽度 | 布局 |
| --- | --- |
| ≥ 1000 px | 左栏 + 舞台 + 右栏遥测 + 控制坞 |
| 820–999 px | 左栏 + 舞台 + 控制坞，右栏隐藏 |
| < 820 px | 舞台 + 控制坞，左右栏都隐藏 |
| 最小尺寸 | 620 × 460 |

![760 px 窄窗口](docs/images/echo-cockpit-760.jpg)

### 悬浮字幕

- 置顶显示，默认宽度为屏幕的 76%，距底部 220 px，高度 190 px。
- 默认 88% 不透明度，鼠标可穿透，不抢当前窗口焦点。
- 显示英文、中文、延迟与 `STANDBY / LOAD / LIVE` 状态。
- `Ctrl+Alt+H` 或底部“显示字幕 / 隐藏字幕”切换。

### 历史与导出

- `LOG` 只显示**本次会话**的字幕；每次启动是一个新的 `session_id`。
- 所有字幕同时写入 `work/captions.db` 的 `captions` 表，字段包括时间、英文、中文、延迟。
- 点“导出记录”会在 `outputs/` 生成：
  - `captions-YYYYMMDD-HHMMSS.srt`
  - `transcript-YYYYMMDD-HHMMSS.md`
- 导出的是当前会话；历史会话保留在 SQLite 中，当前版本没有独立的会话浏览页。

### 快捷键

| 快捷键 | 动作 |
| --- | --- |
| `Ctrl+Alt+S` | 开始 / 停止字幕 |
| `Ctrl+Alt+H` | 显示 / 隐藏悬浮字幕 |
| `Ctrl+Alt+Q` | 退出应用 |
| `Esc` | 退出 Focus Mode |

## 配置

`config.json` 由 `config.example.json` 生成，启动时与默认值深度合并。改完保存，重启应用生效。

### 关键字段

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `audio.source` | `loopback` | `loopback` 系统回环；`microphone` 麦克风 |
| `audio.device` | `""` | 设备名片段；空字符串表示自动选择 |
| `audio.samplerate` | `16000` | Whisper 需要 16 kHz |
| `audio.blocksize_ms` | `30` | 采集块大小 |
| `audio.vad.min_threshold` | `0.008` | 能量阈值下限 |
| `audio.vad.noise_multiplier` | `3.0` | 噪声底倍数 |
| `audio.vad.end_ms` | `300` | 尾静音结束时长 |
| `audio.vad.pre_roll_ms` | `300` | 触发前的预卷 |
| `audio.vad.min_segment_s` | `0.4` | 最短分段 |
| `audio.vad.max_segment_s` | `8.0` | 最长分段 |
| `asr.provider` | `local_whisper` | `local_whisper` / `cloud_openai` |
| `asr.local.model_dir` | `models/faster-whisper-small.en` | Whisper 模型目录 |
| `asr.local.compute_type` | `int8` | CTranslate2 计算类型 |
| `asr.local.cpu_threads` | `8` | Whisper CPU 线程数 |
| `translation.provider` | `local_nllb` | `local_nllb` / `cloud_openai` |
| `translation.local.model_dir` | `models/nllb-200-distilled-600M-ct2-int8` | NLLB 模型目录 |
| `translation.local.compute_type` | `int8` | CTranslate2 计算类型 |
| `translation.local.intra_threads` | `6` | NLLB 线程数 |
| `translation.local.beam_size` | `1` | 低延迟优先 |
| `ui.overlay_alpha` | `0.88` | 悬浮层透明度 |
| `ui.english_font_size` | `13` | 英文起始字号 |
| `ui.chinese_font_size` | `20` | 中文起始字号 |
| `paths.outputs_dir` | `outputs` | 导出目录 |
| `paths.work_dir` | `work` | 日志与 SQLite 目录 |

### 术语表

```json
{
  "glossary": {
    "Transformer": "Transformer",
    "attention": "注意力",
    "gradient descent": "梯度下降",
    "KV cache": "KV 缓存"
  }
}
```

- 本地 NLLB：按术语长度从长到短匹配，最多保护 20 个词，翻译后用占位符还原。
- 云端翻译：把命中的术语与最近 3 条字幕上下文一起放进 prompt。

### 可选云端 provider

```json
{
  "asr": {
    "provider": "cloud_openai",
    "cloud": {
      "base_url": "https://api.openai.com/v1",
      "model": "whisper-1",
      "api_key_env": "ASR_API_KEY"
    }
  },
  "translation": {
    "provider": "cloud_openai",
    "cloud": {
      "base_url": "https://api.openai.com/v1",
      "model": "gpt-4o-mini",
      "api_key_env": "TRANSLATE_API_KEY"
    }
  }
}
```

```powershell
$env:ASR_API_KEY = "..."
$env:TRANSLATE_API_KEY = "..."
python -m translate_app
```

云端 ASR 走 OpenAI-compatible `/audio/transcriptions`，云端翻译走 `/chat/completions`。Deepgram、Azure、阿里云等专用流式协议不在当前实现内，需要新增 adapter。

## 隐私与安全

- **默认离线**：本地 provider 下，音频与文本不离开本机；只有模型下载需要访问 Hugging Face。
- **音频不落盘**：采集块只在内存中流动，仓库不写 WAV / 录音文件。
- **Key 只走环境变量**：`ASR_API_KEY` / `TRANSLATE_API_KEY` 由进程环境读取；不要把 Key 写进 `config.json`、命令历史或截图。
- **敏感目录默认忽略**：`config.json`、`models/`、`work/`、`outputs/`、`.venv/` 都在 `.gitignore` 中。
- **没有浏览器存储**：这是 Tkinter 桌面应用，不使用 localStorage / sessionStorage，也不把 Key 放进 URL。
- **云端边界**：一旦启用 cloud provider，音频片段或文本会发送到你配置的服务商；这时的隐私与留存策略由服务商决定。

## 性能设计

- **CPU 优先**：`int8` 量化、Whisper `beam_size=1`、NLLB `beam_size=1`、单 worker，避免为低延迟堆并行导致争抢。
- **分段有上限**：最长 8 秒，尾静音 300 ms 收句；既给模型足够上下文，也不让一句话无限增长。
- **积压有上限**：队列最多 8 段；宁可丢弃最旧一段并明确提示，也不让字幕延迟越滚越大。
- **UI 有空载策略**：实时约 30 fps、空载约 10 fps；窗口最小化 / 不可见时取消动画调度，恢复时重启。
- **不画假数据**：没有真实音频电平时，遥测只显示 IDLE / 静态条，不伪造音量。

开发机 UI 探针（2026-12，Windows 11，Python 3.12，不含模型推理）：

| 指标 | 实测 |
| --- | --- |
| 空载 UI CPU | 约 1.56% 单核（2 s 窗口） |
| 实时 UI CPU | 约 2.73% 单核（4 s 窗口，注入实时状态） |
| 合成渲染 | 0.203 ms/帧 |
| 实时舞台帧率 | 约 29 fps |
| 实时遥测帧率 | 约 8.2 fps |
| 空载舞台帧率 | 约 9.5 fps |

这些数字只代表本机 UI 线程的空载 / 渲染成本，不包含 Whisper / NLLB 推理；换机器会变化。真实字幕延迟取决于音频长度、CPU、模型与分段策略，当前经验范围约 1.5–3 秒。

## 测试与验收

```powershell
# 单元测试
.\.venv\Scripts\python.exe -m pytest -q

# 语法编译检查
.\.venv\Scripts\python.exe -m compileall -q src tests scripts
```

当前结果：

- `pytest`：4 passed（`test_config` / `test_segmenter` / `test_storage`）
- `compileall`：退出码 0
- 发布前源码扫描：`sk-*` / `ghp_*` / `AKIA*` / 硬编码密码无命中

开发机 UI 验收探针覆盖：

- 1080×680、900×600、760×560 三档布局，控制坞与顶栏控件不越界，正常模式下无垂直重叠。
- Focus Mode 隐藏左右栏与底部控制坞，`Esc` 恢复。
- `A+` / `A-` 字号步进可回到原始值。
- `LOG` 标签页切换、字幕注入、历史文本写入。
- 悬浮层 `topmost`、`layered`、`click-through`、`no-activate` 样式全部生效。
- 字幕中英文堆叠不重叠，舞台渲染 66 个 canvas item 无异常。

## 项目结构

```text
EchoLingo/
├─ src/translate_app/
│  ├─ audio/            # 采集、WAV I/O、能量 VAD
│  ├─ asr/              # faster-whisper 与云端 ASR adapter
│  ├─ translate/        # NLLB 与云端翻译 adapter
│  ├─ ui/               # ECHO COCKPIT、悬浮层、全局快捷键
│  ├─ config.py         # 配置生成、深合并、路径解析
│  ├─ pipeline.py       # 采集 → VAD → ASR → MT → Caption
│  ├─ storage.py        # SQLite、SRT、Markdown
│  └─ __main__.py       # CLI 入口
├─ tests/               # pytest 单元测试
├─ scripts/             # 模型下载、便携构建、安装
├─ docs/images/         # README 截图
├─ config.example.json  # 默认配置模板
├─ pyproject.toml
└─ run.ps1
```

运行时生成、默认不提交：

```text
config.json    # 本地配置（含设备、provider、术语表）
models/        # Whisper / NLLB 权重
work/          # app.log、captions.db
outputs/       # SRT / Markdown 导出
dist/          # PyInstaller 构建产物
```

## 便携构建

```powershell
# 先确认 .venv 与模型都已就绪
.\scripts\build_portable.ps1 -Zip
```

产物：

- `dist/LocalInterpreter/`：PyInstaller onedir 目录
- `outputs/LocalInterpreter-portable.zip`：压缩包（加 `-Zip` 时生成）

构建脚本会先跑 pytest，失败则拒绝构建。当前仓库不附带预构建 zip；需要时在本机生成。可执行文件名沿用 `LocalInterpreter`（产品形态描述），仓库与项目名为 EchoLingo。

## 已知限制

- **不是 <500 ms 会议同传**：当前是 1.5–3 秒级的字幕级低延迟，分段 ASR + 翻译的固有开销还在。
- **CPU 小模型有上限**：`small.en` 对重口音、远场、冷门术语会错；NLLB 偏直译，长难句可能不够口语化。
- **没有 TTS / 说话人分离 / 虚拟声卡**：只做英→中字幕，不合成语音，不区分谁在说话。
- **Windows 专用**：系统回环依赖 `soundcard` 的 MediaFoundation 后端，全局快捷键走 Win32 `RegisterHotKey`；macOS / Linux 未适配。
- **云端只覆盖 OpenAI-compatible**：专用流式 ASR / MT 协议需要自己写 adapter。
- **没有设置页面**：`CFG` 直接用系统默认程序打开 `config.json`，改完重启生效；字号 A+ / A- 只影响当前会话。
- **没有代码签名与自动更新**：便携构建是未签名 exe，Windows SmartScreen 可能提示。
- **模型许可**：NLLB-200 权重遵循 CC-BY-NC 4.0，商用前请自行确认；其他模型遵循各自上游许可。

## 路线图

- `v0.2`：流式 ASR / 更细粒度 endpointing，压低首字延迟；可选 GPU。
- `v0.3`：说话人分离、TTS、虚拟声卡输出、专用云厂商 adapter。
- `v1.0`：签名安装包、自动更新、设置页、历史会话浏览与全文检索。

## 许可

本仓库暂未附 `LICENSE` 文件，代码版权归 Ryan，默认保留所有权利；如需复用请先联系。模型权重不随仓库分发，使用时遵循各自上游许可，其中 NLLB-200 为 CC-BY-NC 4.0。

## 致谢

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M)（Meta AI）
- [Transformers](https://github.com/huggingface/transformers) / [Hugging Face Hub](https://huggingface.co/)
- [soundcard](https://github.com/bastibe/SoundCard)
- Python `tkinter` / `ttk`

---

如果这个项目对你有帮助，欢迎 Star、提 Issue，或把它改成适合你课堂的本地同传舱。
