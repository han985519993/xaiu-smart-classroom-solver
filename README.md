# XAIU 西安外事学院 · 智慧课堂自动答题工具

[![XAIU 西安外事学院](https://img.shields.io/badge/XAIU-%E8%A5%BF%E5%AE%89%E5%A4%96%E4%BA%8B%E5%AD%A6%E9%99%A2-red)](https://www.xaiu.edu.cn/)
[![Platform](https://img.shields.io/badge/platform-Windows%20UIAutomation-0078D6?logo=windows&logoColor=white)](#3-工作原理)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![LLM](https://img.shields.io/badge/LLM-OpenAI%20Compatible%20API-412991)](#6-配置大模型-api)
[![License](https://img.shields.io/badge/license-MIT-green)](./LICENSE)

**XAIU（西安外事学院）智慧课堂**作业 / 测验自动作答工具：通过 Windows **UIAutomation** 读取企业微信「智慧教育平台」窗口里的题目，调用**大模型 API**（DeepSeek / 阿里云百炼等 OpenAI 兼容接口）解题，再回填到页面选项上，并逐题校验勾选结果。

> 标签：`XAIU` · `西安外事学院` · `智慧课堂` · `智慧教育平台` · `UIAutomation` · `pywinauto` · `大模型` · `DeepSeek` · `Python`

> ⚠️ **仅供学习与研究**：本项目用于研究「桌面 UI 自动化 + 大模型结构化输出」的工程实践。请仅在**明确允许使用 AI** 的练习场景中使用，详见 [第 12 节 免责声明](#12-免责声明与使用边界)。

---

## 1. 项目简介

西安外事学院（XAIU）的课程作业与随堂测试在「智慧教育平台」网页端完成，学生在企业微信内置浏览器里打开该平台。本项目是围绕这一场景的**桌面自动化实验**，解决三个具体工程问题：

1. **怎么在没有 API 的老式 WebView 里拿到结构化题目** —— 用 UIAutomation 读取无障碍节点树，而不是抓包或注入脚本；
2. **怎么让大模型返回可直接落地的答案** —— 用 JSON 模式 + 严格的题号/题型/选项校验，而不是解析自然语言；
3. **怎么在自动化出错时保证不误操作** —— 遇到主观题、输入框、图片题一律保守跳过，绝不提交半成品。

整个工具**不修改平台任何数据、不绕过登录、不接触账号密码**：它只是代替鼠标去点「单选/多选」按钮。

---

## 2. 主要特性

| 特性 | 说明 |
| --- | --- |
| 只读扫描 | `--dry-run` 只解析当前页面并打印清单，不点击、不调用 API、不产生费用 |
| 智能筛选 | 只处理类型含「测试」的条目，自动排除已过期、上传类作业与 `ignore_courses` 命中的课程 |
| 三种题型 | 支持**判断**（对/错）、**单选**（A/B/C/D）、**多选**（多字母） |
| 严格校验 | 校验返回的题号完整性、题型合法性、选项是否存在与重复，任何一项不符即重试 |
| 全量回读校验 | 填完后重新读取页面，逐题核对每个选项的勾选状态，不一致则重试 |
| 保守跳过 | 检测到输入框、图片、主观题、题号不连续、题数不符时抛 `Unsafe`，直接放弃本次并返回 |
| 人工复核默认开启 | `auto_submit` 默认 `false`，停在答题卡等你确认后再提交 |
| 断点安全 | 每一步都比对页面 URL，页面被切换就立即停止，不会在错误的页面上乱点 |
| 离线可测 | 解析逻辑纯函数化，`unittest` 用节点快照离线验证，不碰真实 API 与客户端 |
| 密钥不入库 | 真实密钥只存在 `config.json`，已被 `.gitignore` 忽略；仓库只提供 `config.example.json` |

---

## 3. 工作原理

```text
企业微信（内嵌浏览器）
        │  「智慧教育平台」窗口
        ▼
┌──────────────────────────────────────────────┐
│ pywinauto + UIAutomation                     │
│  · 定位标题含「智慧教育平台」的窗口           │
│  · 读 Document 的 URL 判断当前路由            │
│  · 遍历 descendants 得到 Text / RadioButton / │
│    CheckBox 节点快照                          │
└──────────────────────────────────────────────┘
        │  题号 + 题型 + 题干 + 选项（纯文本）
        ▼
┌──────────────────────────────────────────────┐
│ deepseek_solver：批量请求大模型               │
│  · /chat/completions，response_format=json   │
│  · 只接受 {"answers": {"1": "B", "2": ["A","C"]}} │
│  · 校验题号齐全、选项存在且不重复             │
└──────────────────────────────────────────────┘
        │  {题号 → 选项字母集合}
        ▼
┌──────────────────────────────────────────────┐
│ fill：逐题点击选项 → 全量回读校验             │
└──────────────────────────────────────────────┘
```

### 3.1 页面路由识别

平台是 SPA，URL 形如 `https://.../#/HomeWork`。工具取 `#` 之后、`?` 之前的部分做路由：

| 常量 | 路由 | 含义 |
| --- | --- | --- |
| `HOME` | `/HomeWork` | 作业 / 测试列表 |
| `COVER` | `/DoTest` | 试卷封面（可能显示总题数） |
| `DETAIL` | `/DoTestDetails` | 答题页，含答题卡入口 |
| `RESULT` | `/CourseResult` | 成绩页 |

每个动作前后都会重新读 URL 做一致性检查，页面变了就抛异常停止。

### 3.2 题目解析

- 题目头用正则 `^\d+[.．、]\s*[（(]\s*[\d.]+\s*分\s*[）)]` 识别，要求题号从 1 连续递增，并与封面「共计 N 题」交叉核对；
- 控件类型决定题型：`RadioButton` → 单选（选项为「对/错」时判为判断），`CheckBox` → 多选；
- 选项文字与字母标记必须一一对应，否则判定页面结构异常；
- 出现 `Edit` / `Image` / `ComboBox` 或「填空题 / 简答题 / 主观题 / 论述题 / 上传附件」等文字，**直接跳过整份试卷**。

### 3.3 填答与校验

`fill()` 对每个选项先 `ScrollIntoView()`，再按需要的状态 `select()` 或 `toggle()`；写完后重新抓快照，逐题比对「期望集合」与「实际选中集合」，两轮仍不一致就放弃并不提交。

---

## 4. 环境要求

- **Windows 10 / 11**（依赖 UIAutomation，macOS / Linux 不支持）
- **Python 3.9+**
- **企业微信** 桌面版，且能正常打开「智慧教育平台」窗口
- 一个 OpenAI 兼容的大模型接口密钥（DeepSeek 官方、阿里云百炼等）

---

## 5. 安装

```powershell
git clone https://github.com/han985519993/xaiu-smart-classroom-solver.git
cd xaiu-smart-classroom-solver

# 建议使用虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 安装依赖
python -m pip install -r requirements.txt
```

`requirements.txt` 只依赖 `pywinauto`（自动带入 `comtypes`、`pywin32` 等），大模型调用使用标准库 `urllib`，**不需要** `openai` SDK。

---

## 6. 配置大模型 API

### 6.1 生成配置文件

```powershell
Copy-Item config.example.json config.json
```

`config.json` 已被 `.gitignore` 忽略，**永远不会被提交**。仓库里只有不含密钥的 `config.example.json`。

### 6.2 字段说明

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `api_key` | string | API 密钥。留空时回退读取环境变量 `DASHSCOPE_API_KEY` 或 `DEEPSEEK_API_KEY` |
| `base_url` | string | OpenAI 兼容地址，如 `https://api.deepseek.com`、`https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `model` | string | 模型名，如 `deepseek-chat`、`deepseek-v4.1-flash` |
| `batch_size` | int | 每次请求携带的题目数量，默认 20；题目多时调小可降低单次失败影响 |
| `temperature` | float | 采样温度，客观题建议 0～0.3 |
| `timeout_sec` | int | 单次请求超时秒数，默认 60 |
| `auto_submit` | bool | `true` 时校验通过自动交卷；**默认 `false`**，保留人工复核 |
| `include_makeup` | bool | 是否处理「补交作业」 |
| `ignore_courses` | string[] | 课程名关键词黑名单，命中则不处理 |

### 6.3 用环境变量代替密钥

不想把密钥写进文件时：

```powershell
$env:DASHSCOPE_API_KEY = "你的密钥"
python main.py
```

`config.json` 里的 `api_key` 留空即可。

---

## 7. 使用

### 7.1 准备

1. 在企业微信中打开「智慧教育平台」窗口，进入作业列表；
2. **只保留一个**平台窗口（工具靠窗口标题定位，多开会拒绝执行）；
3. 确保企业微信与本工具的**运行权限一致**（否则读不到无障碍节点）。

### 7.2 只读试跑（强烈建议先做）

```powershell
python main.py --dry-run
```

会打印扫描到的原始条目数、过滤后数量、每条过滤原因，以及可作答测试的序号／标题／课程／截止日期。**整个过程不点击、不调用 API**。

### 7.3 正式作答

```powershell
python main.py
```

- 列表模式：回车全做，输入 `1,2` 只做指定项，`q` 退出；
- 已在试卷封面或答题页时：直接处理当前测试；
- 完成后停在**答题卡**页面，由你核对并在企业微信里点「提交答案」；
- 到成绩页或回到列表后按回车，工具会尝试读取分数并返回。

Windows 用户可直接双击 **`一键启动.bat`**（等价于 `python main.py`，支持透传参数如 `--auto-submit`）。

### 7.4 自动提交

```powershell
python main.py --auto-submit        # 或把 config 里 auto_submit 设为 true
```

校验通过后自动点「提交答案」，**没有人工复核机会**。首次使用请保持默认的手动模式。

---

## 8. 目录结构

```text
xaiu-smart-classroom-solver/
├── main.py                  # CLI 入口：参数解析、配置校验、列表选择、页面分发
├── uia_client.py            # UIAutomation 适配：窗口定位、节点快照、列表扫描、题目解析、填答与校验
├── deepseek_solver.py       # 大模型调用：分批请求、JSON 模式、答案校验、失败重试
├── test_tool.py             # 离线单元测试（解析 / 过滤 / 重试 / 不误提交）
├── config.example.json      # 配置模板（api_key 为空）
├── 一键启动.bat             # Windows 一键运行
├── 使用说明.md              # 快速上手与排查手册
├── requirements.txt         # 依赖清单
├── LICENSE                  # MIT
└── .gitignore               # 忽略 config.json、__pycache__ 等
```

> 本仓库**不包含** `config.json`（含真实密钥）与 `__pycache__/`（字节码缓存）。

---

## 9. 测试

```powershell
python -m unittest -v test_tool
```

用例覆盖：

| 用例 | 验证内容 |
| --- | --- |
| `test_marx` / `test_electronics` | 72 题（22 判断 + 32 单选 + 18 多选）与 20 题单选两种真实页面结构的完整解析 |
| `test_unsafe` | 输入框、图片、题号断号、题数不符、上传附件等异常一律拒绝 |
| `test_filters` / `test_report` / `test_badge` | 课程过滤、补交开关、过滤原因统计、`NEW` 角标 |
| `test_dry` | `--dry-run` 绝不调用 API、绝不点击 |
| `test_api` / `test_retry` | 网络异常与坏响应下的重试与兜底 |
| `test_no_submit_on_error` | 校验失败时**不提交**并安全返回 |

测试需要两份界面节点快照（`marx2_dump.txt`、`dianzhuang_dump.txt`，每行 `控件类型 | 文本`）。把它们放进 `samples/` 目录，或用环境变量指定：

```powershell
$env:DUMP_DIR = "D:\path\to\dumps"
```

缺少样本时相关用例会**自动跳过**而不是报错。测试全程离线，不会访问真实 API，也不会操作企业微信。

---

## 10. 安全与容错设计

- **保守优先**：任何无法确定的结构（输入框、图片题、题号不连续、页面变化）都选择放弃本次操作，宁可不做也不做错；
- **不做半成品提交**：填答后必须全量回读一致才进入提交环节；
- **页面一致性检查**：每次抓快照前后比对 URL，防止页面在读取过程中切换；
- **超时保护**：所有等待都有 15 秒上限，不会无限挂起；
- **密钥隔离**：`config.json` 被 `.gitignore` 忽略，仓库内不含任何密钥；
- **不改平台数据**：工具不触碰账号、密码、Cookie，也不调用平台任何非界面接口。

---

## 11. 常见问题

| 现象 | 处理 |
| --- | --- |
| 等待「智慧教育平台窗口」超时 | 确认平台是**独立窗口**且已加载完成；只保留一个平台窗口；企业微信与本工具权限一致 |
| 扫描到 0 份 | 当前只读「未完成」标签页，请手动切换；检查 `ignore_courses` 是否误伤 |
| HTTP 401 | 密钥无效或已过期，检查 `api_key` |
| HTTP 429 / 其他错误 | 查看终端打印的服务端原始信息，核对余额、模型名与 `base_url` |
| 提示某题「控件组异常」 | 该题结构（如图片题、填空）超出支持范围，手动完成即可 |
| 提交超时 | 先检查平台是否已收到答案，避免重复提交 |

---

## 12. 免责声明与使用边界

1. **本项目仅供学习与研究**，用于演示 Windows UIAutomation 与大模型结构化输出的结合；
2. **请仅在明确允许使用 AI 辅助的场景使用**。多数课程的作业与测验要求学生独立完成，使用本工具可能违反课程规定或校纪校规，后果由使用者自行承担；
3. 运行时会**把题目内容发送给你配置的第三方大模型服务**，可能产生费用，也意味着题目数据离开了本机，请自行评估合规性与隐私风险；
4. 模型的答案**不保证正确**；工具只校验「勾选与模型回答一致」，不校验「答案与标准答案一致」；
5. 开始作业可能触发计时，选项可能被平台自动保存，请在了解规则的前提下使用；
6. 作者与西安外事学院（XAIU）不对因使用本工具造成的任何成绩、学业或纪律后果负责；
7. 若你认为本项目不适用于你所在的场景，请不要运行它。

---

## 13. 许可

[MIT](./LICENSE) © 2025 han985519993
