# multicrawl 全方位测试报告

生成时间：2026-12-02
范围：Python 库（`C:\code\multicrawl`）+ 插件（`C:\code\multicrawl-plugin`）

## 1. pytest 单元/集成测试（离线）

基线（提交 `d3edac2` 前）：**25 passed in 1.39s**（test_schema / test_infer / test_history / test_bilibili_scraper）

本次补齐（提交 `b854f98`）：**71 passed in 2.02s**（新增 test_config 16 项 + test_auth 17 项 + test_mediacrawler 13 项，共 46 项）

子代理再补（test_cli 12 项 + test_infer 9 项 + test_platforms 7 项 + test_history 追加 3 项，共 31 项）后全量回归：

> **最终：102 passed in 4.82s**（deps 重建后复测 102 passed in 3.75s）

## 2. CLI 黑盒测试（行协议）

脚本：`C:\code\_cli_test_wrapper.py` + `C:\code\_cli_test.ps1`
隔离：`TEST_USER_DATA` 重定向用户数据目录，不污染真实 `~/.multicrawl` 凭证。

结果：**PASS 54 / FAIL 0**（pwsh 7）

> 注意：脚本须在 **pwsh 7**（`C:\Program Files\PowerShell\7\pwsh.exe`）下运行；
> Windows PowerShell 5.1 对 native 命令管道存在时序问题（拿到前一个请求的响应），非 CLI 缺陷。

覆盖 9 节：

| 节 | 断言数 | 内容 |
|---|---|---|
| 错误路径 | 3 | 坏 JSON 不崩、未知命令、缺参报错 |
| 基础命令 | 9 | health/list-platforms/status（三态：ready/expired/need_login） |
| search 校验 | 2 | 缺 platform/keyword 报错 |
| 单平台真实采集 | 8 | bilibili 记录数、去重、infer 补全、保存落盘 |
| all 平台 | 5 | targets=6、report=6、失败平台有原因 |
| 历史 | 9 | history 索引、history-detail、失败也写历史 |
| save 导出 | 4 | csv+xlsx 落盘、坏格式报错 |
| login/logout | 10 | login 双行协议（waiting_scan→done）、logout 单平台/全部 |
| 边界 | 4 | count 坏值回退、中文文件名、路径穿越防护 |

## 3. 插件 HTTP 路由端到端测试（真实凭证）

脚本：`C:\code\_plugin_http_test.ps1`，对 `http://127.0.0.1:49790/multicrawl-api` 发真实请求。

结果：**PASS 34 / FAIL 0**

覆盖 7 节：

| 节 | 断言数 | 内容 |
|---|---|---|
| 基础命令 | 9 | health 全 ok（含 playwright_browser）、status 三态 |
| HTTP 错误路径 | 5 | 未知命令、缺参、路径穿越、坏批次 |
| 真实搜索单平台 | 8 | bilibili/zhihu/weibo/kuaishou 成功；douyin/xhs 过期失败原因明确 |
| all 平台 | 3 | ≥3 平台成功、targets=6 report=6 |
| 搜索+保存 | 2 | save_formats csv/xlsx 均落盘 |
| 历史与事后导出 | 5 | history、history-detail、save 批次、坏格式报错 |
| login | 2 | HTTP 层只回最终行 phase=done + 完整 status（双行协议仅 CLI 直连可见，属预期） |

## 4. Python API 冒烟测试

脚本：`C:\code\_api_smoke.py`，直接 import `multicrawl` 逐项断言公开 API 行为。

结果：**27 项 ALL PASS**

覆盖：

- `list_platforms()` / `list_methods()`（bilibili ids=['api','mediacrawler']）
- `schema.normalize_record`：坏数值→None（`int("1.9e3")`→None 为设计行为）
- `infer` 系列：content_type 边界（bilibili duration 61→横屏中长视频、60→竖屏短视频）、
  duration_bucket、engagement、enrich 三字段
- `Credentials.from_dict` 过滤未知字段、`default_save_path` 文件名清洗
- history / auth / cli 公开面（与 CLI 黑盒重叠部分）

## 5. 平台真实采集验证

| 平台 | 主方式（direct/api/f2/xhs） | MediaCrawler 候选项 |
|---|---|---|
| bilibili | ✅ 公开 API（真实 5 条） | ⚠️ 未测（B 站无 cookie，MC bilibili 强制登录） |
| zhihu | ✅ cookie + search_v3（真实 2 条） | ✅ cookie 注入（真实 5 条） |
| weibo | ✅ cookie + ajax（真实 2 条） | ✅ cookie 注入（真实 5 条） |
| douyin | ⚠️ 风控（verify_check）——登录修复后重新扫码待验证 | ⚠️ 无 cookie（凭证已清理） |
| xiaohongshu | ⚠️ 账号风控（无搜索权限）——登录态已保留，网页端过人机验证后重试 | ⚠️ 无 cookie（凭证已清理） |
| kuaishou | ✅ 页面算签名直连（真实 5 条） | ⚠️ 需 cookie 串（登录修复后已保存 cookie） |

## 6. 本次测试修复的问题

1. `config.ensure_playwright_node()`：沙箱把 `C:\code\multicrawl-deps\playwright\driver\node.exe`
   降级为 Low IL，导致 Edge 在用户目录（`~/.multicrawl/browser_profile`）启动时报
   `Failed to create a ProcessSingleton ... Lock file can not be created! Error code: 5`。
   修复：由 playwright 包位置自动推断 deps 根目录并加入 blocked 列表，自动切换到
   `C:\Program Files\nodejs\node.exe`（设置 `PLAYWRIGHT_NODEJS_PATH`）。
   验证：修复后快手直连（`launch_persistent_context` + 用户目录 profile）真实采集成功。
2. `_mc_run.py`：CDP 端口由 MC 默认 9222 改为 multicrawl 预启动浏览器的 9333
   （`MULTICRAWL_MC_CDP_PORT` 环境变量）。
3. `cli.py` count=0 静默改回 20 的问题（`int(raw) if raw not in (None, "") else 20`）。
4. `history.py` export_batch 循环内死代码移除。
5. `d3edac2 fix: export_batch 对不支持的导出格式抛 ValueError 而非静默忽略`。
6. **登录态失效全面处理**（提交 `aef9351`）：登录前清理旧 token（防网页自动识别过期 token）、
   登录后探针验证（zhihu /api/v4/me、weibo 主站 ajax、douyin passport、xhs selfinfo）、
   采集器失效识别（zhihu 401/403、weibo Visitor System/非 JSON、douyin 401/403、MC exit != 0）
   自动 `mark_expired` 清凭证、UI 搜索后刷新登录状态。
7. **抖音/快手登录修复**（提交 `8df7a37`）：douyin 与 kuaishou 的 Playwright profile
   分拆（`~/.multicrawl/douyin_profile` 与 `~/.multicrawl/kuaishou_profile`），消除互相清登录态；
   快手登录检测改为 `passToken`（MediaCrawler 的登录判据）+ 登录后保存 `kuaishou_cookie` 串；
   抖音探针对风控响应不再误判失效回滚。
8. **小红书风控不误清凭证**：服务端「没有权限访问」属账号风控（非登录态失效），
   登录态保留并提示网页端完成人机验证；「登录/cookie/session/已过期」仍自动清理。
9. **CLI stdin/stdout 强制 UTF-8**（`cli.py` 的 `_force_utf8_stdio()`）：宿主插件以 UTF-8
   写请求行时，中文系统 GBK 解码产生孤儿 surrogate 导致 `'utf-8' codec can't encode
   character '\udcaf'`（B 站搜索复现）。修复后 B 站/zhihu/weibo CLI 与 HTTP 层中文关键词均正常。

## 7. 已知说明

- douyin 当前登录态已过期被自动清理（凭证清空 + expired 标记）；xhs 属账号风控，
  登录态已保留——两者都需重新扫码登录（douyin）或在网页端完成人机验证（xhs）后恢复采集。
- kuaishou 主方式（direct）依赖 Playwright profile（登录后自动保存）；
  走 MediaCrawler 候选项需要 `kuaishou_cookie` 串（登录修复后已自动保存）。
- 依赖目录 `C:\code\multicrawl-deps`（106 包）由自研安装器 `_rebuild_deps.py` 构建，
  无 wheel 改动、无 extras 全家桶、无 sdist 根文件污染。
