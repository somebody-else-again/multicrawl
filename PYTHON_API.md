# multicrawl Python 库调用指南

面向 **用 Python 代码调用** multicrawl 的开发者 / Agent。安装与仓库说明见 [README.md](README.md)；DSH 插件使用说明见 `../multicrawl-plugin/README.md`。

> 定位：6 个内容平台（B站 / 知乎 / 微博 / 抖音 / 小红书 / 快手）统一为 **一个 `search()` 函数 + 一套 18 列记录**。登录态由使用者扫码获得，持久化在 `~/.multicrawl/`，库本身不内置任何凭证。

---

## 0. 30 秒上手

```python
import multicrawl as mc

mc.search("bilibili", "人工智能", 10)        # B站无需登录，直接出结果
recs, report, batch_id = mc.search_report("人工智能", 20)   # 6 平台，带逐平台成败报告
mc.save_records(recs, "out.xlsx")             # .csv / .xlsx
```

需要登录的平台先扫码一次（弹出本机 Edge，手机扫码）：

```python
from multicrawl import auth
auth.login("zhihu")          # 弹浏览器 → 扫码 → 自动落盘
auth.status()                # 看每个平台是 ready / expired / need_login
```

---

## 1. 安装与依赖

| 平台 / 功能 | 需要安装 | 说明 |
|---|---|---|
| B站、知乎、微博 | 无 | 纯标准库 |
| 抖音 | `pip install -e ".[douyin]"`（curl_cffi） | 直连搜索接口，跳过 `a_bogus` 签名 |
| 快手 | `pip install -e ".[kuaishou]"`（playwright + httpx） | 页面算签名，浏览器用本机 Edge |
| 小红书 | `pip install -e ".[xiaohongshu]"` + `git clone Spider_XHS` | 签名库不是 pip 包，见 §6 |
| 扫码登录（任意平台） | `pip install -e ".[login]"`（playwright） | 浏览器 channel 默认 `msedge` |
| Excel 导出 | `pip install -e ".[excel]"`（openpyxl） | CSV 不需要 |
| MediaCrawler 候选方式 | `git clone MediaCrawler` + 对应平台依赖 | 见 §6 |

一次装全：`pip install -e ".[all]"`。

```bash
python -m multicrawl.cli <<< '{"command":"health"}'   # 或在 Python 里 from multicrawl.cli import check_health
```

`check_health()` 返回 `{"python", "playwright", "playwright_browser", "curl_cffi", "httpx", "openpyxl"}`，值是 `"ok"` / `"missing"` / `"error: ..."`。注意 **playwright 可用时会真的 headless 启动一次 Edge** 来探测 `playwright_browser`。

---

## 2. 核心 API

### 2.1 搜索

```python
mc.search(platform, keyword, count=20, credentials=None, **kwargs) -> list[dict]
```

- `platform`：`bilibili | zhihu | weibo | douyin | xiaohongshu | kuaishou`（`mc.list_platforms()`）。
- `credentials=None` 时自动读 `~/.multicrawl/credentials.json`；也可传 `Credentials(...)` 或 dict。
- `**kwargs` 透传给平台采集器，常用：`headless=False`（快手默认弹可见窗口，可传 `headless=True`）；`method=` 用于切换候选方式（见 §3）。
- **返回：已去重的 18 列 dict 列表**，`count` 是「尽力而为」，实际可能少于请求数。
- 失败抛 `RuntimeError`（文案区分「已清除凭证」/「已保留」/「风控」，见 §5）。

```python
mc.search_all(keyword, count=20, platforms=None, credentials=None, **kwargs) -> list[dict]
```
多平台合并，**单平台失败静默跳过**，只返回成功平台的结果。

```python
mc.search_report(keyword, count=20, platforms=None, credentials=None,
                 method=None, record=True, **kwargs) -> (records, report, batch_id)
```
推荐用它替代 `search_all`：每个平台的成败都写进 `report`，不会静默丢。

```python
report == {
  "bilibili":   {"ok": True,  "count": 30, "error": ""},
  "zhihu":      {"ok": False, "count": 0,  "error": "知乎需要登录 Cookie（z_c0）…"},
}
```
`record=True`（默认）同时写入搜索历史，返回的 `batch_id` 可事后回看/导出（§4）。

> `method` 必须是**所有目标平台都支持**的方式，否则不支持的平台计入失败。唯一 6 平台通用的是 `mediacrawler`，但它要求每个平台都有 cookie，而 B站永远没有——实际用 `method` 时请只传 `platforms=` 支持它的子集。

### 2.2 枚举

```python
mc.list_platforms()            # ['bilibili', 'zhihu', 'weibo', 'douyin', 'xiaohongshu', 'kuaishou']
mc.list_methods("douyin")      # [{'id': 'direct', 'name': '直连搜索接口', 'tier': 1}, {'id': 'mediacrawler', ...}]
mc.list_methods()              # {platform: [...]} 全量
```

### 2.3 导出

```python
mc.save_records(records, "data.csv")     # utf-8-sig，Excel 直接打开不乱码
mc.save_records(records, "data.xlsx")    # 冻结表头 + 列宽
mc.default_save_path("人工智能", "xlsx") # ~/Documents/multicrawl/<用户名>_人工智能_<时间戳>.xlsx
```
后缀只支持 `.csv` / `.xlsx`，其他抛 `ValueError`。

### 2.4 18 列记录

| 列 | 类型 | 说明 |
|---|---|---|
| `platform` | str | 平台 id |
| `title` / `author` / `url` | str | 标题 / 作者 / 链接 |
| `publish_time` | str | `YYYY-MM-DD HH:MM:SS`（东八区）或空 |
| `content_type` | str | 自动推断：横屏中长视频 / 竖屏短视频 / 图文笔记 / 专栏文章 / 微博帖子 |
| `duration_bucket` | str | 自动推断：<1分钟 / 1-3分钟 / 3-10分钟 / 10-30分钟 / >30分钟 / 图文/文章 |
| `engagement_level` | str | 自动推断：现象级(≥10万) / 爆款(≥1万) / 热门(≥1000) / 一般(≥100) / 冷门 |
| `play_count` `like_count` `comment_count` `share_count` `coin_count` `favorite_count` `danmaku_count` | int\|None | 平台没有的指标为 `None`。搜索接口不返回的列恒 None：抖音/小红书 `play_count`、快手 `comment_count`（详见 §10） |
| `duration_sec` | int | 秒 |
| `data_source` | str | `real` 等 |
| `keyword` | str | 本次搜索词 |

`content_type / duration_bucket / engagement_level` 三列由 `multicrawl.infer` 根据平台 + 时长 + 互动量自动补全，原始接口不返回。推断规则可单独调用：`from multicrawl.infer import infer_content_type, infer_duration_bucket, infer_engagement`。

---

## 3. 平台与采集方式

| 平台 | 默认方式（tier） | 候选 | 登录 | 关键点 |
|---|---|---|---|---|
| bilibili | `api` 公开API (1) | mediacrawler | 无需 | 先访问首页拿 `buvid3` 防 412；`share_count/coin_count` 为 None |
| zhihu | `api` Cookie+搜索接口 (1) | mediacrawler | `z_c0` | 401 判失效；403 视为风控不清凭证 |
| weibo | `api` Cookie+主站接口 (1) | mediacrawler | `SUB` | 勿用 m.weibo.cn；游客会被重定向到 Sina Visitor System → 判失效 |
| douyin | `direct` 直连搜索接口 (1) | mediacrawler | `sessionid` + msToken | 跳过 `a_bogus` 签名；401 清凭证；403 / `verify_*` 风控保留凭证；空 data 限流重试一次；`play_count` 恒 None |
| xiaohongshu | `xhs` Spider_XHS签名 (2) | mediacrawler | `web_session` | 需 Spider_XHS 仓库 + node；「没有权限」/ 461 / 471 → 风控保留凭证；`play_count` 恒 None（浏览量需详情页） |
| kuaishou | `direct` 页面算签名直连 (3) | mediacrawler | 持久 profile（双 cookie） | **默认 `headless=False` 弹窗**；`result≠1` 仅文案含「未登录」才清凭证；`comment_count` 恒 None |

传 `method=`：

```python
mc.search("zhihu", "AI", 20, method="api")            # 显式（与默认相同）
mc.search("zhihu", "AI", 20, method="mediacrawler")   # 走 MediaCrawler，需本地仓库
```

翻页已实现：B站/微博最多 50 页，知乎 `offset+=20`，抖音 `offset+=10`，快手 `pcursor` 到 `no_more`，小红书由 Spider_XHS 内部翻到 `require_num`。**评论抓取未实现**（MediaCrawler 通道硬编码 `ENABLE_GET_COMMENTS=False`）。

---

## 4. 登录态管理（`multicrawl.auth`）

> `login / logout / status / mark_expired` **不在 `multicrawl` 顶层**，必须 `from multicrawl import auth`。

```python
from multicrawl import auth
auth.login("douyin")                       # 弹 Edge → 手机扫码 → 自动提取 cookie → 落盘
auth.login("kuaishou")                     # 快手用独立持久 profile（Page 双 cookie 齐全才算成功）
auth.status()                              # 见下
auth.logout("zhihu")                       # 清单平台
auth.logout()                              # 等价 "all"，清全部凭证 + profile
```

`status()` 返回：

```python
{
  "bilibili":     {"ready": True,  "need_login": False, "state": "ready",      "detail": ""},
  "zhihu":        {"ready": False, "need_login": True,  "state": "need_login", "detail": ""},
  "weibo":        {"ready": False, "need_login": True,  "state": "expired",    "detail": "登录态已失效（HTTP 401）"},
}
```
三态：`ready` 可直接采集 / `expired` 曾登录但已失效（凭证已清，UI 应提示「重新登录」）/ `need_login` 从未登录。

**登录流程保证**（v0.1.0 当前实现）：
- 扫码前会清掉本平台旧 cookie 与 profile，避免旧 token 被误认为新登录；
- 扫码窗口被关 / 超时 → 抛 `RuntimeError`，**不改动磁盘上的旧凭证**；
- 登录成功后立即调平台接口验证（知乎 `/api/v4/me`、微博搜索、抖音 passport、小红书 selfinfo、快手双 cookie），验证失败 → 清凭证 + 标 `expired` + 抛「登录态验证失败」；
- 登录页打不开（网络）→ 抛「xx登录页打开失败」，不会误报成「扫码超时」。

### 凭证对象

```python
from multicrawl import Credentials, load_credentials
c = load_credentials()                     # 读 ~/.multicrawl/credentials.json
Credentials(zhihu_cookie="z_c0=...")       # 也可手动构造，传给 search(credentials=c)
Credentials.from_env()                     # 读 MULTICRAWL_ZHIHU_COOKIE 等环境变量
```
字段：`zhihu_cookie, weibo_cookie, xhs_cookie, douyin_cookie, douyin_ms_token, kuaishou_profile_dir, kuaishou_cookie, expired, extra`。
文件：`~/.multicrawl/credentials.json`；抖音 / 快手持久浏览器 profile：`~/.multicrawl/douyin_profile/`、`~/.multicrawl/kuaishou_profile/`。

---

## 5. 错误与风控语义

所有采集失败都是 `RuntimeError`，**文案决定你该怎么做**：

| 文案含 | 含义 | 凭证 | 调用方应做 |
|---|---|---|---|
| `已清除凭证` / `登录态已过期` | 登录态失效，库已清 cookie 并标 `expired` | 已清 | 提示用户 `auth.login(platform)` |
| `风控` / `已保留` / `签名` | 账号风控或签名拦截，**不是**登录失效 | 保留 | 稍后重试、降低频率；持续失败再重新扫码 |
| `需要登录` / `请扫码` | 从未登录 | — | `auth.login(platform)` |
| `没有登录态 Cookie，MediaCrawler 方式需要登录态` | 走 `method="mediacrawler"` 但无 cookie | — | 改默认方式或先登录 |
| `登录页打开失败` | 网络问题 | 不动 | 检查网络重试 |

风控判定基于平台返回的业务码 / HTTP 状态 / 文案词表（例如小红书 HTTP 461/471 + `verifyuuid`、抖音 `search_nil_type=verify_*`、快手 `error_msg` 不含「未登录」）。词表在 `platforms/<p>.py` 的 `_RESTRICTED_WORDS / _EXPIRED_WORDS` 或采集函数内注释处，平台改文案时需同步。

---

## 6. 环境变量

| 变量 | 作用 |
|---|---|
| `MULTICRAWL_ZHIHU_COOKIE` `MULTICRAWL_WEIBO_COOKIE` `MULTICRAWL_XHS_COOKIE` `MULTICRAWL_DOUYIN_COOKIE` `MULTICRAWL_DOUYIN_MSTOKEN` `MULTICRAWL_KUAISHOU_COOKIE` `MULTICRAWL_KUAISHOU_PROFILE` | `Credentials.from_env()` 读取；也可直接传 dict |
| `SPIDER_XHS_DIR` | Spider_XHS 仓库目录（默认 `../Spider_XHS`） |
| `MEDIACRAWLER_DIR` | MediaCrawler 仓库目录（默认 `../MediaCrawler`） |
| `MULTICRAWL_BROWSER_CHANNEL` | playwright 浏览器 channel，默认 `msedge` |
| `MULTICRAWL_NODE_BIN` / `MULTICRAWL_PLAYWRIGHT_NODE` / `MULTICRAWL_DEPS_DIR` / `MULTICRAWL_NODE_SCAN_DSH` | node / 依赖目录定位（沙箱环境用，见 `config.ensure_node / ensure_playwright_node`） |

`MULTICRAWL_MC_*` 系列是 `_mc_run.py` 内部传参，调用方不用设置。

---

## 7. 搜索历史（`multicrawl.history`）

```python
from multicrawl import history
history.list_history(limit=50)             # [{'batch_id','keyword','time','platforms',...}] 新→旧
history.load_batch(batch_id)               # 整个批次 dict（含 records）
history.export_batch(batch_id, ["csv","xlsx"])  # 事后导出，返回路径列表；坏格式 ValueError
history.delete_batch(batch_id)                 # 删除历史记录+批次缓存；已导出的 csv/xlsx 文件保留
history.delete_all_history()                   # 清空全部历史，返回删除条数；导出文件保留
```
`search_report(record=True)` 会自动写入；文件在 `~/.multicrawl/history/`（`history.jsonl` 索引 + `batches/<batch_id>.json`）。`delete_batch` 只移索引行和批次文件，**不会删除 `saved` 里记录的导出文件**（可能在用户任意目录）。

---

## 8. CLI（JSON 行协议）

不写 Python 也能用：`python -m multicrawl.cli`，**stdin 每行一个 JSON 请求，stdout 每行一个 JSON 响应**，日志走 stderr。

```json
{"command":"list-platforms"}
{"command":"status"}
{"command":"login","platform":"zhihu"}          → 先 {"phase":"waiting_scan"} 再 {"phase":"done"} 或 {"phase":"error"}
{"command":"search","keyword":"AI","platform":"all","count":20,"save_formats":["csv","xlsx"]}
{"command":"history","limit":20}
{"command":"history-detail","batch_id":"..."}
{"command":"delete-history","batch_id":"..."}    → 删历史记录+批次缓存，导出文件保留
{"command":"delete-all-history"}                 → 清空全部历史，导出文件保留
{"command":"save","batch_id":"...","formats":["xlsx"]}
{"command":"logout","platform":"zhihu"}  或  {"command":"logout"}
{"command":"health"}
```

`search` 返回 `{"ok", "records", "report", "batch_id", "targets", "saved"}`；`platform` 可为 `"all"`。注意 **`cli.main()` 每次进程实际只处理一条请求**（stdin 关闭即退出），插件侧是每次请求新起进程。

---

## 9. 给 Agent / 自动化调用的建议

1. **先 `auth.status()` 再采集**：`need_login` 的平台直接跳过并在报告里说明，不要盲搜。
2. **用 `search_report` 不用 `search_all`**：失败的 `error` 文案要带给用户，特别是「已清除凭证」vs「风控保留」的区别。
3. **`count` 不要一次要太多**：每平台翻页间隔 0.4–1.2 秒，`count=200` 单平台可能跑 1–2 分钟；6 平台 `count=20` 是合理默认。
4. **凭证只由使用者扫码提供**：不要尝试从别处复制 cookie 写进 `credentials.json`；库会主动验证，无效 cookie 会被清掉。
5. **快手默认弹可见浏览器窗口**：后台 / 服务端场景传 `headless=True`。
6. **不要轮询**：平台风控与请求频率强相关，连续采集之间留间隔；本库没有内置定时功能。

---

## 10. 已知边界

- 评论抓取、定时 / 批量关键词、代理池：未实现。
- MediaCrawler 通道：需要本地仓库 + 各平台 cookie；B站不适用。当前 MC 的浏览器登录流程在无头模式下会卡在 `popup_login_dialog`（尚未修复），实际采集请用各平台默认方式。
- 小红书分类依赖错误文案词表，上游改文案需更新 `_RESTRICTED_WORDS / _EXPIRED_WORDS`。
- 抖音搜索接口不返回真实播放量（`statistics.play_count` 恒为 0），故 `play_count` 恒为 None；真实播放量需走视频详情接口（未实现）。
- 快手搜索 feed 不返回评论数（`comment` 字段为 `{"us_c": 0}`，无 count），故 `comment_count` 恒为 None。
- 抖音登录后验证走 `urllib` 直连 passport 接口，非浏览器指纹偶尔返回空 → 会被判失效（实测误判率低，若频繁可改用 curl_cffi 客户端探测）。
- `status()` 的 `ready` 只代表「有凭证」，不代表「一定能采」；真正的失效在采集时由平台返回判定。
