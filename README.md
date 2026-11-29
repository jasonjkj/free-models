# free-models

免费 LLM 模型池工具集。把「哪些免费模型能用、哪个最快、失效了换谁」这件事做成一套自包含的
纯 Python 工具：自适应权重排序 → OpenAI 兼容调用 → 周检看门狗自动换新 → 额度扫描。

- 纯 stdlib + `pyyaml`（仅 config 解析用），**零私有依赖**
- 运行态与代码分离：所有密钥/状态放 `FREE_MODELS_HOME`，仓库内只留示例
- 主接口兜底**默认关闭**，不会把某个生产后端悄悄绑进来

> **开源版本 `0.5.4`**（见 `pyproject.toml` / `free_models/__init__.py`）。纯 stdlib + `pyyaml`，
> 零私有依赖；运行态与代码分离，仓库只含示例。

---

## 对外两个函数（快速上手）

本包最常用的入口是**两个函数**——柯里化工厂 + 高阶直调：

```python
from free_models import create, call

# ① 柯里化工厂：首次调用固化「档位 + 会话 ID」，返回可反复调用的会话实例
chat = create("mid")            # 档位 low/mid/high，缺省 mid；自动生成 conversation_id
chat("你好")                    # 单次调用；同档内一个后端坏了自动换下一个
chat("继续")                    # 同一会话（上下文 + 缓存跟着 conversation_id 走）
create("mid")                   # 想开新对话 → 再 create 一次（= new 一个新实例）
create("mid", "会话ID")          # 传已有 ID → 续接该会话（cache/conversations/<id>.json）

# ② 高阶直调：直传 provider + 模型名，单次精确调用（不轮转）
text = call("nvidia", "meta/llama-3.2-11b-vision-instruct", "ping")
```

- **默认档 mid**：日常任务走 mid；简单任务（翻译/摘要/抽取）降 `low` 以免被慢模型拖累；`high` 救急。
- **选后端**：该档候选 = 分级表（随包 `data/levels.json`，运行时 `$FREE_MODELS_HOME/free_levels.json` 可覆盖）
  × 运行态 `free_providers.json`，按实时排序分降序；某档无匹配则回退全池。
- 旧的 `client.chat_free_model(system, user, ...)` **保留不动**（对拍证据），新代码建议用上面两个函数。
- 上述两个函数即为对外主接口。

---

## 目录结构

```
free-models/
├── free_models/                 # 可导入的包（pip install 提供 console 入口）
│   ├── paths.py                 # 运行态路径单锚点（FREE_MODELS_HOME）
│   ├── io_utils.py              # 原子写（tmp + os.replace，防半截文件）
│   ├── api.py                   # ★ 对外两个函数：create() / call() / Session（运行时调用入口）
│   ├── levels.py                # ★ 分级解析：low/mid/high → 候选后端（运行时覆盖 + 随包默认表）
│   ├── free_pool.py             # 自适应池：排序 + record_call 更新 EMA
│   ├── client.py                # 调用客户端：遍历免费后端 → 可选主兜底
│   ├── config_bff.py            # 项目 config.yaml 读取代理（主后端解析）
│   ├── token_scan.py            # 额度扫描（OpenRouter 实时 + 国内平台表）
│   ├── watchdog.py             # 周检失效 → 规则化自动换新
│   ├── scan_sources.py          # 候选源探测（只读）
│   ├── adapters/                # 非 OpenAI 兼容 provider 的适配层（可扩展）
│   │   └── __init__.py          # adapter 注册表 + 分派
│   └── data/                    # 随包数据（package_data）
│       └── levels.json          # ★ 分级默认表（镜像 .skills 产物；运行时 free_levels.json 可覆盖）
├── scripts/                     # 薄 shim（re-export main），保留旧路径直接运行
│   ├── watchdog.py              # → free_models.watchdog:main
│   └── scan_sources.py          # → free_models.scan_sources:main
├── tests/                       # pytest（全离线，纯 stdlib）
├── config.example.json          # free_providers.json 模板
├── config.example.yaml          # config.yaml 模板（主兜底，默认关）
├── .env.example                 # API key 模板
├── pyproject.toml / requirements*.txt / pytest.ini
└── LICENSE                      # MIT
```

## 环境要求

- Python ≥ 3.10
- 依赖：`pyyaml`（运行）、`pytest`（开发）

## 安装

```bash
cd free-models
pip install -r requirements.txt        # 或: pip install -e .
pip install -r requirements-dev.txt    # 跑测试才需要
```

装好后提供 3 个 console 入口（等价于 `python3 -m free_models.<模块>`）：

| 命令 | 等价 | 用途 |
| --- | --- | --- |
| `free-models-watchdog` | `python3 -m free_models.watchdog` | 周检失效 → 自动换新 |
| `free-models-scan` | `python3 -m free_models.token_scan` | 额度扫描 |
| `free-models-scan-sources` | `python3 -m free_models.scan_sources` | 候选源探测 |

作为其他项目的依赖（公开仓，按 tag 固定）：

```bash
pip install "free-models @ git+https://github.com/jasonjkj/free-models.git@v0.5.4"
```

数据目录由 `FREE_MODELS_HOME` 指定。

## 快速开始

```bash
# 1. 准备运行态目录（缺省 ~/.config/free-models）
export FREE_MODELS_HOME=~/.config/free-models
mkdir -p "$FREE_MODELS_HOME"

# 2. 放入配置表与密钥
cp config.example.json "$FREE_MODELS_HOME/free_providers.json"
cp config.example.yaml "$FREE_MODELS_HOME/config.yaml"    # 可选，主兜底用
cp .env.example "$FREE_MODELS_HOME/.env"                  # 填真实 key

# 3. 看当前排序 / 扫额度 / 跑看门狗
python3 -m free_models.free_pool
free-models-scan            # 或 python3 -m free_models.token_scan
free-models-watchdog        # 或 python3 -m free_models.watchdog
```

## 运行态目录（`FREE_MODELS_HOME`）

代码与状态分离——**这层永远不进仓库**（`.gitignore` 已挡）。

| 文件 | 作用 | 模板 |
| --- | --- | --- |
| `free_providers.json` | provider 表真源（URL / key 名 / 模型 / 权重） | `config.example.json` |
| `.env` | API key（`<NAME>_API_KEY=...`） | `.env.example` |
| `config.yaml` | 主后端兜底配置 | `config.example.yaml` |

路径覆盖：
- `FREE_MODELS_HOME` → 整个运行态根目录（缺省 `~/.config/free-models`）
- `FREE_MODELS_CONFIG` → 单独指定 `config.yaml` 路径（缺省 `$FREE_MODELS_HOME/config.yaml`）

## 模块说明

### `free_models.free_pool` — 自适应池

- 唯一键 `(provider, model)`，每个模型记录 `weight / avg_ms / success_rate / total_calls / total_success`。
- 排序分：`provider_weight × model_weight × (success_rate+ε)² / (avg_ms+1)^0.3`
  （成功率权重 2.0，速度权重 0.3；常数在文件顶部 `ALPHA / SPEED_WEIGHT / SUCCESS_WEIGHT`）。
- `record_call(...)` 用指数移动平均更新：`avg_ms` 与 `success_rate`，衰减系数 `ALPHA=0.8`。
  - 稀疏条目（`models_detail` 缺 `total_calls/total_success`）用 `m.get(...,0)+1` 容错。
- `get_sorted()` 内部把 `models`（真源）里尚未出现在 `models_detail` 的新模型补进明细，不重复追加。
- CLI：`python3 -m free_models.free_pool` 打印当前排序与推荐后端。

### `free_models.client` — 调用客户端

- `chat_free_model(system_prompt, user_prompt, *, max_tokens=150, temperature=0.8, record_pool=True, retry_gap=0.0, parse=None)`
  - 取 `free_pool.get_sorted()[:3]` 依次调用 `/chat/completions`。
  - key 读取顺序：项目 `.env` → 环境变量。
  - 成功后记入池；单后端异常/空内容/`parse` 返回 `None` → 换下一个。
  - `parse`：把原始文本转成目标结构的可选函数；抛异常或返回 `None` 都算该后端失败。
  - 全部失败 → 走主兜底（见下），仍失败返回 `None`。
- `get_key(env_name)`、`load_backends()`、`_call_backend(...)` 均为细粒度可测单元。
- 无配置表 / 空表 → `load_backends()` 返回 `[]`，不硬编码任何后端。

### `free_models.adapters` — 非 OpenAI 兼容适配层

池子里绝大多数 provider 是「纯 OpenAI 兼容 + Bearer key」，直接走默认路径。少数需要自定义请求构造的
用一个具名 adapter 承接：provider 配置里加 `adapter: "<name>"`，`client._call_backend` 据此分派。

- adapter 契约：`chat(backend, system_prompt, user_prompt, max_tokens, temperature) -> str`
  （返回 content 文本；空串/抛异常 = 该后端失败，由 client 记失败并换下一个）。
- 带 `adapter` 的 provider 由 adapter 自行处理鉴权，不参与「无 key 跳过」判定。
- 通过 `register(name, module)` 注册 adapter（扩展/测试用）；未知 adapter 名按该后端失败处理（不崩溃）。

### `free_models.config_bff` — 配置读取代理

- **只读本项目 `config.yaml`**（经 `paths.config_path()`），绝不读别的部署配置。
- `get_main_backend()`：仅当 `main_backend.enabled` 为真且 `base_url/model/api_key_env`
  齐全时返回 dict，否则 `None`——**默认关闭**是刻意设计（见「设计要点」）。
- `load()` 幂等缓存 + 失败静默返回 `{}`（永不上抛）；`reset_cache()` 供测试。
- `set_main_backend_provider(fn)`：安装**宿主动态主后端解析器**，让宿主把「实时配置」
  注入本包，而无需把配置复制进本仓（见「宿主接线」）。
  - 签名：`set_main_backend_provider(provider: Callable[[], dict | None] | None) -> None`
  - `provider` 为无参可调用，返回主后端 dict（同 `get_main_backend()` 的返回结构）或
    `None`；安装后 `get_main_backend()` **优先**调用它，传 `None` 恢复内置 `config.yaml` 解析。
  - provider 抛异常 → `get_main_backend()` 返回 `None`（fail-safe，绝不上抛）。
  - 用法：
    ```python
    from free_models import config_bff

    config_bff.set_main_backend_provider(lambda: {
        "name": "main",
        "base_url": "https://your-endpoint.example.com/v1",
        "model": "your-model-id",
        "api_key_env": "MAIN_API_KEY",
        "api_mode": "chat_completions",
    })
    # 之后免费后端全失败时，client 会经它调用主接口补档
    config_bff.set_main_backend_provider(None)   # 恢复内置解析（默认关）
    ```

### `free_models.token_scan` — 额度扫描

实时抓 OpenRouter `:free` 列表 + 交叉验证 pricepertoken + 内置国内平台额度表，输出固定 JSON。

```bash
python3 -m free_models.token_scan              # 全部
python3 -m free_models.token_scan --openrouter # 只扫 OpenRouter
python3 -m free_models.token_scan --json       # 纯 JSON（action/data 结构）
```

输出结构：`{ action: "send"|"quiet", scanned_at, data: { openrouter, pricepertoken_crosscheck, cn_platforms, limits_summary } }`。
> `CN_PLATFORMS` 是**静态表**（活动额度会变，每条带 `verified` 核实日期），失效需**人工**更新。

### `free_models.watchdog` — 失效看门狗

每周探测免费模型是否失效，按规则自动换新，**0 token**（不调用主模型）。`main()` 返回
**退出码**，stdout/stderr 分档严格如下（`disabled: true` 的 provider 一律跳过）：

| 结果 | 条件 | stdout | stderr | 退出码 |
| --- | --- | --- | --- | --- |
| OK | 每个 provider 都有健康的免费模型 | 空 | 空 | `0` |
| FIX | 有模型失效但找到替代 → 更新该 provider `models` | `[免费池] 已自动换新 N 个模型: …` | 空 | `0` |
| ALERT（无替代） | 某 provider 全失效且找不到替代 | 空 | `<name> 无替代免费模型！` + `有 provider 全部失效且无替代，需要人工介入！` | `1` |
| ALERT（空表） | `providers` 为空 | 空 | `配置表为空，需要人工介入！` | `1` |
| 静默跳过 | 未注册探测规则的 provider（不在 `PLATFORMS`）全失效 | 空 | 空 | `0` |

- **ALERT = 退出码 `1`**：看门狗只打 stderr，**是否通知由调用方决定**（本仓不做通知；
  宿主部署态包装 `scripts/proxy/free_model_watchdog.py` 负责 cron + notify webhook）。
- 探测异常（`list_models`/`test_model` 抛错）也归入 `any_error` → 退出码 `1`。
- FIX 写盘只改 `models`（及清理对应 `models_detail` 条目）+ 追加 `_updated` 时间戳，**不动 `weight`**。

「选新模型」是规则化的，无需 LLM：接口能通（200）→ 输出干净（无 `drafting/选项/...` 分析腔、长度 ≤500）→ 第一个全过的入选。
候选筛选：模型 ID 含 `flash/lite/mini/nano/speed/haiku/deepseek-v4/lightning`，OpenRouter 额外放行 `:free` 后缀。
只改 `models` 列表，**不动 `weight`**。未注册探测规则的平台（不在 `PLATFORMS`）全失效时静默跳过。

### `free_models.scan_sources` — 候选源探测

只读探测：对候选源各挑几个免费模型发最小真实请求，打印 ✅/❌ 与失败原因。**不修改任何配置**，用于人工决定往池里加谁。

## 配置参考

### `free_providers.json`（provider 表真源）

```json
{
  "providers": [
    {
      "name": "openrouter",
      "base_url": "https://openrouter.ai/api/v1",
      "api_key_env": "OPENROUTER_API_KEY",
      "weight": 1.0,
      "disabled": false,
      "models": ["deepseek/deepseek-r1:free"],
      "models_detail": [
        {"model": "deepseek/deepseek-r1:free", "weight": 1.0, "avg_ms": null,
         "success_rate": 1.0, "total_calls": 0, "total_success": 0}
      ]
    }
  ]
}
```

整个文件是一个对象，仅含一个顶层键 `providers`（provider 数组）。每个 provider 的字段：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | string | ✅ | provider 标识（唯一键的一半）；须与 `PLATFORMS` 里的探测规则名一致才有自动换新 |
| `base_url` | string | ✅ | OpenAI 兼容根地址（调用拼 `/chat/completions`，探测拼 `/models`） |
| `api_key_env` | string | ✅ | key 的环境变量名；实际值从 `.env` 或环境变量读（`client.get_key`） |
| `adapter` | string | ➖ | 非 OpenAI 兼容后端的适配器名；有它则走 adapter 分派（见 `free_models.adapters`）；无则走默认 OpenAI 兼容路径 |
| `weight` | number | ➖ | **provider 级权重**，参与排序分，默认 `1.0`；看门狗**不改它** |
| `disabled` | bool | ➖ | 为 `true` 时排序（`get_sorted`）与调用（`load_backends`）都跳过；默认 `false` |
| `models` | string[] | ➖ | 该 provider 的模型**真源**列表（半唯一键 `(provider, model)`）；看门狗失效换新只改这里 |
| `models_detail` | object[] | ➖ | 每模型运行指标，由 `free_pool.record_call` 维护；可留空 / 缺字段，代码自动补齐 |

`models_detail[]` 每个条目（半唯一键的另一半在 `model`）：

| 字段 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `model` | string | — | 模型 ID，与 `models[]` 对应 |
| `weight` | number | `1.0` | **模型级权重**，参与排序分 |
| `avg_ms` | number \| null | `null` | 平均耗时（毫秒）；`null` 时排序按缺省 `1000` 计 |
| `success_rate` | number | `1.0` | 成功率（EMA，`ALPHA=0.8`） |
| `total_calls` | int | `0` | 累计调用次数 |
| `total_success` | int | `0` | 累计成功次数 |

- 排序分（`free_pool._score`）：`provider weight × model weight × (success_rate+0.01)^2 / (avg_ms+1)^0.3`。
- `get_sorted()` 会把 `models[]` 里尚未出现在 `models_detail` 的新模型**自动补全**（不重复追加）。
- 稀疏条目容错：`record_call` 对缺 `total_calls/total_success` 的条目用 `m.get(...,0)+1`。
- 运行态追加字段 `_updated`（ISO 时间戳）：看门狗成功换新后写入，非配置真源，可忽略。

### `.env`

```ini
OPENROUTER_API_KEY=
NVIDIA_API_KEY=
SILICONFLOW_API_KEY=
```

### `config.yaml`（主兜底，默认关）

```yaml
main_backend:
  enabled: false               # ← 默认关；要启用改 true 并填全字段
  name: main
  base_url: https://your-endpoint.example.com/v1
  model: your-model-id
  api_key_env: MAIN_API_KEY
  api_mode: chat_completions   # 或 codex_responses
```

## 设计要点

1. **主兜底默认关闭。** 免费后端全失败就返回 `None`，**绝不**静默改调某个主接口。
   要启用必须显式在 `config.yaml` 写 `main_backend.enabled: true` 且字段齐全——这是防止把
   生产策略悄悄拖进独立项目的开关。
2. **路径单锚点。** 所有运行态路径只经 `free_models/paths.py` 一处解析；换环境只设
   `FREE_MODELS_HOME`，测试只 monkeypatch 该模块。
3. **原子写。** `io_utils.write_json_atomic` 用「同目录 tmp + fsync + `os.replace`」，
   进程被 kill 也不会留半截 JSON 毒死状态文件（tmp 必须同目录，跨文件系统 `os.replace` 会 EXDEV）。
4. **代码与状态分离。** 仓库只含代码与 `*.example`；真实 key/配置/额度表落在 `FREE_MODELS_HOME`。
5. **不硬编码后端。** 无配置表即无后端；默认路径请求只带普通 `User-Agent`，不冒充任何特定客户端。

## 集成方式

本包为独立库，任何项目按 tag 引入即可：

```bash
pip install "free-models @ git+https://github.com/jasonjkj/free-models.git@v0.5.4"
```

- 数据目录由 `FREE_MODELS_HOME` 指定（缺省 `~/.config/free-models`）。
- 宿主可把实时「主后端」注入本包（`config_bff.set_main_backend_provider(...)`，动态跟随），
  也可只用 `create()` / `call()` 的默认池。
- 所有路径只经 `free_models/paths.py` 解析；换环境只设 `FREE_MODELS_HOME`。

## 版本与发布

**tag 是唯一版本锚点。** 改公开契约（入口 / 函数签名 / `free_providers.json` / 输出 JSON 结构）
必须 bump + 打新 tag：

1. 改代码/契约 → `python3 -m pytest -q` 全绿 → 契约变更则 bump 版本
   （`pyproject.toml` 的 `version` 与 `free_models/__init__.py` 的 `__version__` **两处一致**）。
2. `git tag vX.Y.Z` → 推 `main` + tag。
3. 消费方把 pin 改到新 tag 并重装。

> 纯文档/测试改动**不** bump、**不**打 tag。

## 测试

```bash
python3 -m pytest -q      # 98 passed（全离线，纯 stdlib）
```

TDD 覆盖：路径解析、原子写、池排序/记录（含稀疏条目容错与 provider/model 权重、`avg_ms` 缺省、
`disabled` 跳过）、config 代理（启用/关闭/字段不全 + `set_main_backend_provider` 注入/复位/异常
fail-safe）、客户端（.env 优先、逐后端回退、parse 语义、主兜底关闭 + 经 provider 补档、
adapter 分派/免 key/未知 adapter 容错）、看门狗（OK/FIX/ALERT/空表/未知平台退出码语义）、
分级解析（默认表/运行时覆盖/按排序分筛选/无匹配回退/无 key 剔除/adapter 免 key）、
对外 API（`create` 柯里化语义/同档轮转/会话缓存落盘复用/`call` 直调/错误语义/`Session` 可调用）、
`free_providers.json` 字段 schema 与示例文件完整性。

## 状态与后续

- **已完成**：核心模块 + 全离线测试 + 文档；打包（`free_models` 包 + `free-models-*` console 入口）；
  对外调用 API `free_models.api`（`create` 柯里化工厂 / `call` 高阶直调）+ 分级解析 `free_models.levels`
  + 随包分级表 `data/levels.json`；运行参数外层可配（`config.yaml` 的 `free_models:` 段，内置出厂默认）。
- **v0.5.4**：免费模型分档数据刷新（2026-11-29 实测）——OpenRouter mid 换 `particle-ai/particle-1:free`，
  `data/levels.json` 与 `output/` 产物对齐（修复默认表指向已下架模型）。
- **v0.5.3**：技能目录 `.skills/` → `skills/`（与宿主命名一致），同步修正文档与脚本内的路径引用；
  安装章节的目录示例改为通用写法，不再写本机绝对路径。
- **v0.5.2**：移除一个绕过服务商访问控制的三方适配器（实现 / 门禁数据 / 示例 provider / 相关测试），
  池子只保留纯 OpenAI 兼容 provider；非兼容后端仍可经自定义 adapter 扩展。

## License

MIT（见 `LICENSE`）。
