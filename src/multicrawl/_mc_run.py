# -*- coding: utf-8 -*-
"""MediaCrawler 启动引导（由 mediacrawler.search 以 subprocess 运行）。

原则：不改动 MediaCrawler 目录内任何文件。做法：
1. 把 MediaCrawler 目录放进 sys.path 并 chdir 过去（让 MC 的内部相对引用正常工作）；
2. 先 `import config` 拿到 MC 的 config 模块，在内存里覆盖本次运行需要的值
   （main.py 里 `import config` 拿到的就是同一个模块对象）；
3. 再以 `runpy.run_path(..., run_name="__main__")` 执行 main.py，走它的
   `tools.app_runner.run(main, async_cleanup)` 正常生命周期。

通过环境变量传参（避免命令行长度/转义问题）：
  MULTICRAWL_MC_DIR       MediaCrawler 仓库目录（必须）
  MULTICRAWL_MC_PLATFORM  平台 id：bili/dy/ks/wb/xhs/zhihu
  MULTICRAWL_MC_KEYWORD   搜索关键词
  MULTICRAWL_MC_COUNT     期望条数
  MULTICRAWL_MC_COOKIES   平台 cookie 串（可空；非空则 LOGIN_TYPE=cookie）
  MULTICRAWL_MC_CDP_PORT  CDP 调试端口（multicrawl 预启动的浏览器，默认 9333）
  MULTICRAWL_MC_OUTPUT    数据输出目录（绝对路径，默认 ~/.multicrawl/mc_out）
"""
import os
import sys

mc_dir = os.environ.get("MULTICRAWL_MC_DIR") or ""
if not os.path.isdir(mc_dir):
    print(f"MediaCrawler 目录不存在: {mc_dir}", file=sys.stderr)
    sys.exit(1)

os.chdir(mc_dir)
sys.path.insert(0, mc_dir)

# 先于 main.py 的 `import config`，拿到的就是会被覆盖的同一模块对象
import config  # noqa: E402

config.PLATFORM = os.environ["MULTICRAWL_MC_PLATFORM"]
config.KEYWORDS = os.environ["MULTICRAWL_MC_KEYWORD"]
config.CRAWLER_TYPE = "search"
config.CRAWLER_MAX_NOTES_COUNT = int(os.environ.get("MULTICRAWL_MC_COUNT") or 20)
config.ENABLE_GET_COMMENTS = False
config.ENABLE_GET_SUB_COMMENTS = False
config.ENABLE_GET_MEDIA = False
config.ENABLE_GET_WORDCLOUD = False
config.SAVE_DATA_OPTION = "json"
config.MAX_CONCURRENCY_NUM = 1

# CDP：连接 multicrawl 预先启动的浏览器（独立 profile，位于用户目录）
config.ENABLE_CDP_MODE = True
config.CDP_CONNECT_EXISTING = True
config.CDP_DEBUG_PORT = int(os.environ.get("MULTICRAWL_MC_CDP_PORT") or 9333)
config.CDP_HEADLESS = True
config.HEADLESS = True
config.SAVE_LOGIN_STATE = False
config.AUTO_CLOSE_BROWSER = False  # 浏览器由 multicrawl 预启动/回收

out_dir = os.environ.get("MULTICRAWL_MC_OUTPUT") or os.path.join(
    os.path.expanduser("~"), ".multicrawl", "mc_out")
config.SAVE_DATA_PATH = out_dir
os.makedirs(out_dir, exist_ok=True)

cookies = os.environ.get("MULTICRAWL_MC_COOKIES", "")
config.COOKIES = cookies
if cookies:
    config.LOGIN_TYPE = "cookie"

# 执行 main.py（其 __main__ 分支走 tools.app_runner.run 完整生命周期）
sys.argv = ["main.py"]
import runpy  # noqa: E402

runpy.run_path(os.path.join(mc_dir, "main.py"), run_name="__main__")
