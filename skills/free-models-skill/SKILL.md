# SKILL：免费模型 —— 查询 · 分级 · 测速

> 给 agent 读的操作手册。把「查哪些免费模型能用 → 验能不能用 → 分低/中/高 → 接入池子 → 测速」做成一套可复读的流程。
> 不依赖脆弱脚本：**平台怎么变，就照着这里的「去哪查、怎么判」重新查一遍即可**。

## 目录约定

- **本 skill（定义/手册）**：`skills/free-models-skill/`
  - `SKILL.md` —— 本手册
  - `provider-sources.json` —— **provider 查询注册表**（固化各源地址/机读端点/免费判据）
  - `query_provider.py` —— 按注册表打机读接口查模型（免费查询快速通道）
  - `bench_free.py` —— 测速脚本
  - `diagnose.py` —— provider 诊断（key 体检 + 模型探测 + 错误码归类）
  - `refresh.py` —— **一键刷新**：查（列模型）→ 测（探测/计时）→ 可选回填（`--apply`，不改档位）
  - `check_output.py` —— **产物自检**：校验 `providers/*.json` 结构合规，退出码 0/1（可当提交前门禁）
- **本 skill 的输出产物**：`output/free-models-skill/`（`providers/<provider>.json` + 测速结果）
- 根 `AGENTS.md` 有一行指针指向本手册。

## 0. 什么时候用这份 skill

- 需要**更新某个 provider 的免费模型清单**（模型下架/换新）
- 需要**给模型分低/中/高等级**（选够快够用的档）
- 需要**确认某个免费模型当前能不能用**
- 需要**测免费模型的访问速度**（挑最快的兜底）

## 1. 总流程（5 步）

1. **查** —— 按 §2 清单，去各 provider 的官方页面查「当前有哪些免费模型」
2. **验** —— 按 §4 发一个最小请求，确认这个模型真能用
3. **分** —— 按 §3 规则，给该 provider 的 `low` / `mid` / `high` **各挑 1 个模型**（每档只要 1 个）
4. **写** —— 结果写进 `output/free-models-skill/providers/<provider>.json`（结构见 §7）
5. **测** —— 跑 `bench_free.py`（§5），把实测延迟回填进 JSON

> 核心原则：**默认走 mid**。简单任务（翻译/摘要/抽取）降级走 low，避免被慢的高档模型拖累；high 只在 low/mid 搞不定时救急。

## 2. 查站清单（只覆盖指定的 5 个 provider；去哪查、怎么判免费）

> provider 范围：**由用户指定，只保留 4 个** —— `openrouter` / `nvidia` / `sensenova`（日日新）/ `agnes-ai`。
> **不要自行扩张 provider**；新增前先确认用户明确要它。

| provider | 去哪查（docs_url） | 怎么判「免费」 | 机读端点 |
|---|---|---|---|
| **openrouter** | https://openrouter.ai/models?max_price=0 | `pricing.prompt=="0"` 或 id 以 `:free` 结尾；也可直接用免路由 `openrouter/free`。规则=每日额度+RPM/TPM+高峰排队（今日 429、明早又能用） | ✅ 免 key（唯一） |
| **nvidia** | https://build.nvidia.com/models | 页面标 Free + **免费 credits（注册赠 1,000，按额度免费）**；全模型共享 40 req/min；`nvapi-` 前缀 key | ✅ 需 key |
| **sensenova**（日日新） | https://platform.sensenova.cn | **时长制配额**（非 token 制）；当前模型 `sensenova-6.8-flash` / `-flash-lite`（均 reasoning），重置周期未知 | ❌ 看网页 |
| **agnes-ai** | https://wiki.agnes-ai.com/ | OpenAI 兼容；实测可用 `agnes-2.5-flash`（真免费，入出 $0）/ `agnes-3.0-flash`；`pro` 系需付费，20 rpm 硬限含图像；`2.0-flash` 已废弃 | ✅ 需 key |

> 基线：**2026-12-21 实测**（Windows / Mac 两台各跑一遍，结论一致，`refresh.py --timeout 12~15`）——
> `openrouter` 484~488 个模型中免费 **18** 个（20 RPM / 50 RPD，三档见 `output/`）；
> `sensenova` 7 个模型、无 pricing=0，但 `sensenova-6.8-flash` / `-flash-lite` 实测可用（1.7~2.4s）；
> `nvidia` `/models` 能列 33 个但免费标 **0**，两个档位模型 chat 全部 12~15s 超时 → 两台机器都不可用；
> `agnes-ai` 列模型与 chat 全 `URLError`（直连不可达）→ 两台机器都不可用。
> 免费清单轮换快，用前按 §1 重跑 `refresh.py`。
>
> **换档只看实测，别信历史 JSON**：2026-12-21 这轮就换掉了两处——`particle-ai/particle-1:free` 404 下架、
> `nvidia/nemotron-3-ultra-550b-a55b:free` 报 400/404，替代为 `nemotron-3.5-super-vl:free`（mid）与
> `openrouter/free` 免路由（high，自动挑免费模型救急）。

> 查的时候重点看三样：**定价是不是 0**、**有没有速率限制（req/min、req/day）**、**有没有有效期/额度上限**。三者中任一不确定，就按 §4 实测。

### 2.1 机读快速通道（优先走这条，别每次重新撒网）

各 provider 的查询地址/接口**已固化**在 `skills/free-models-skill/provider-sources.json`
（字段：`models_endpoint` / `auth` / `docs_url` / `free_signal` / `notes`）。查询时直接跑：

```bash
python3 skills/free-models-skill/query_provider.py              # 列出全部 provider 的查询入口
python3 skills/free-models-skill/query_provider.py openrouter   # 打接口列模型（免 key，自动标出免费）
python3 skills/free-models-skill/query_provider.py nvidia       # 无接口 → 提示去看 docs_url
python3 skills/free-models-skill/diagnose.py nvidia             # 诊断：key 是否有效 + 模型是否可用 + 错误码归类
```

- **有 `models_endpoint` 的**：直接打接口拿模型清单；`auth=none` 的免 key（当前仅 openrouter）。
- **`models_endpoint = none` 的**：只能看 `docs_url` 网页 + 控制台额度。
- 地址变动 / 加新 provider：**只改 registry 这一个文件**，脚本与手册自动跟着走。

## 3. 分级规则（low / mid / high）

判据只看两个**能查、能测**的客观信号：① 参数量（模型名里的 `b`，如 2.6b / 29b / 120b）；② 实测延迟（§5 测速）。

| 等级 | 判定 | 典型 | 用途 |
|---|---|---|---|
| **low** | 参数量几 B（≈ ≤ 10b）的小模型 / 专用小模型 | 2.6b、8b、翻译/抽取小模型 | 无脑批量、纯翻译/摘要/抽取 |
| **mid** | 主流通用模型，够强且够快 —— **默认档** | **DeepSeek**、**Mistral**、29b~31b 通用模型 | 日常任务默认全用它 |
| **high** | 大参数 / 推理型，能力强但可能慢 | ≥ 70b、reasoning 系、超长上下文 | 只在 low/mid 搞不定时救急 |

补充判定：
- 名字含 `reasoning` / `think` / `r1` / `o1` → 倾向 **high**。
- 名字含 `flash` / `lite` / `mini` / `nano` / `instant` / `speed` → 倾向 **low**（除非参数量很大）。
- **每个 provider 每档（low/mid/high）只保留 1 个模型 id** —— 产物是「三档三模型」，**不要堆长列表**。
- 同一模型**可同时占多档**（例如某 provider 只有一个可用模型，则它同时填 low/mid/high 三档）。
- **若某 provider 只有一个可用模型，则该模型同时填 low / mid / high 三档。**

## 4. 验证可用性

1. 把 key 放进 `$FREE_MODELS_HOME/.env`（缺省 `~/.config/free-models/.env`），格式 `KEY_ENV=xxx`；本仓自测可临时放仓根 `.env`（已 gitignore）。
2. 发一个最小请求（等价于 `bench_free.py` 所做的事）：

```bash
curl -sS -m 20 https://<base_url>/chat/completions \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"model":"<model-id>","messages":[{"role":"user","content":"ping"}],"max_tokens":5}'
```

3. **判定**：HTTP 200 且 `choices[0].message.content` 非空 = 可用。

| 返回 | 含义 | 处置 |
|---|---|---|
| 200 + 有内容 | ✅ 可用 | 落档、接入 |
| 401 / 403 | key 无效或无权限 | 换 key，或该 provider 跳过 |
| 404 | 模型已下架 / 名字错了 | 去 §2 重查替换 |
| 429 | 限流（免费额度波动） | **不是坏**，稍后重试；测速时标注"限流" |
| 5xx / timeout | 平台临时故障 | 稍后重试，勿急于判死 |

## 5. 测速与一键刷新（辅助脚本）

> **测速方法论**（来自宿主 `latency-benchmarking`，已蒸馏）：
> - 每 provider 至少测 **3 次**；每次记录「耗时 + HTTP 状态码 + 返回 `model` 名」（API 常把请求映射成别的名字，需对照下方跨 provider 命名映射防认名错）。
> - **`finish_reason` 语义**：`length` → 增大 `max_tokens`；`stop` 但 content 空 → 输出落在 `reasoning_content`，`max_tokens` 给到 **200+** 才稳定拿正文。
> - **测速脚本别用「Python subprocess 拼 key」**：bash+curl 直接 `$ENV_VAR` 优于拼字符串传 key（后者可能被安全扫描掩码破坏 Authorization 头）。
>
> 跨 provider 同名模型命名映射（回填/对拍防认名错）：
> - `deepseek-v4-flash`：SiliconFlow=`deepseek-ai/DeepSeek-V4-Flash`、NVIDIA NIM=`deepseek-ai/deepseek-v4-flash`、百度千帆/日日新=`deepseek-v4-flash`。

**一键刷新（推荐）** —— 把「查 → 测 → 回填」串成一条命令：

```bash
python3 skills/free-models-skill/refresh.py                  # 刷新全部 provider（只探测，不写盘）
python3 skills/free-models-skill/refresh.py nvidia           # 单个 provider
python3 skills/free-models-skill/refresh.py nvidia --models a,b   # 额外探测候选模型
python3 skills/free-models-skill/refresh.py nvidia --apply    # 回填 latency_ms / verified_ok / updated_at
```

> `refresh.py` **只回填实测数据，不自动改档位** —— 低/中/高仍按 §3 规则由人来挑。

**单纯测速**：

```bash
python3 skills/free-models-skill/bench_free.py                    # 测 output 下 providers/*.json 的全部模型
python3 skills/free-models-skill/bench_free.py --provider openrouter
python3 skills/free-models-skill/bench_free.py --json             # 输出 JSON，便于回填
```

输出：`provider | model | 耗时ms | 成败`（失败附状态码/异常名）。
用实测耗时回填 JSON（§7 的 `latency_ms`），据此微调档位。

## 6. 接入免费池

把 **mid 档** 模型填进运行态 `free_providers.json` 对应 provider 的 `models` 列表（该文件在 `$FREE_MODELS_HOME`，**永不入库**）：

```json
{
  "name": "openrouter",
  "base_url": "https://openrouter.ai/api/v1",
  "api_key_env": "OPENROUTER_API_KEY",
  "weight": 1.0,
  "models": ["<mid 档模型 id>"]
}
```

排序/调用交给 `free_models.free_pool` + `client`（见仓 `docs/DESIGN.md`），本 skill 只负责「查到 → 验过 → 分好档 → 填进去」。

### 6.1 接入运行时 API（新路径，推荐）

本包对外两个函数（`free_models.api`，见仓 `docs/DESIGN.md` §「对外 API」）：

```python
from free_models import create, call
chat = create("mid")                      # 固化「档位 + 会话 ID」；默认 mid
chat("你好"); chat("继续")                 # 同档内一个后端坏了自动换下一个
call("nvidia", "<model>", "ping")         # 高阶：直传 provider + 模型名，单次精确调用
```

它按 **档位** 选候选 —— 候选来自**分级表**与运行态 `free_providers.json` 的交叉：
- **随包默认表**：`free_models/data/levels.json`（**由本 skill 产物生成**，见 §7 末）；
- **运行时覆盖**：`$FREE_MODELS_HOME/free_levels.json`（同结构，改这里可即时生效，无需重装）。

> 所以本 skill 的产物除了给人看（`output/…/providers/*.json`），还应**镜像进 `free_models/data/levels.json`**，
> 让运行时 API 用上最新分级；用户临时改档则写运行态 `free_levels.json`。

## 7. JSON 结构（`output/free-models-skill/providers/<provider>.json`）

```json
{
  "provider": "openrouter",
  "base_url": "https://openrouter.ai/api/v1",
  "api_key_env": "OPENROUTER_API_KEY",
  "source": "https://openrouter.ai/models?max_price=0",
  "updated_at": "2026-10-17",
  "levels": {
    "low":  "<model-id>",
    "mid":  "<model-id>",
    "high": "<model-id>"
  },
  "latency_ms": {
    "<model-id>": 850
  },
  "notes": "免费模型会轮换，更新前先按 §2 重查"
}
```

- **`levels.*` 是「每档 1 个模型 id」字符串**（不是列表）；单模型 provider 三档填同一个 id。
- `latency_ms` 由 §5 测速回填，可为空。
- `verified_ok`（可选）记录 §4 实测通过的模型 id。
- **只放 `api_key_env`（变量名），绝不放 key 值**（安全红线，见 §8）。
- 每次更新都改 `updated_at`。
- **改完产物跑一次自检**：`python3 skills/free-models-skill/check_output.py`
  —— 校验「每档 1 个非空字符串 + 字段齐全 + 无内联密钥」，输出 `N/M 合规`，退出码 0 才算通过（可当提交前门禁）。
- **同步进随包默认表**：把各 `providers/<provider>.json` 的 `levels` 汇总写进
  `free_models/data/levels.json`（shape：`{"providers": {"<name>": {"low":…,"mid":…,"high":…}}}`），
  这样运行时 API（§6.1）自动用上最新分档。

## 8. 红线

- **不编造模型 id / 价格 / 额度**：查不到就写 `[待核实]`，按 §4 实测后再落。
- **真实 key 只落 `FREE_MODELS_HOME`**：`providers/*.json` 里只写 `api_key_env` 变量名，**绝不内联 key 值**；key 由 `bench_free.py` 运行时从 `.env`/环境变量读取。
- 免费模型**随时轮换**：`output/` 里的 JSON 是「某次查询的基线」，**用前先重查**。
