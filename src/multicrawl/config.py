# -*- coding: utf-8 -*-
"""路径、UA、登录凭证模型与用户目录存储（通用多平台采集）。

登录凭证（cookie / token / 登录态）一律由使用者通过「浏览器扫码登录」获得，
并持久化到用户目录 ``~/.multicrawl/``（可随时删除）。插件不内置、不写死
任何本机敏感文件路径或搜索关键词。

| 平台       | 登录方式       | 保存内容                      |
|------------|----------------|-------------------------------|
| bilibili   | 无（公开接口） | —                             |
| zhihu      | 扫码           | zhihu_cookie                  |
| weibo      | 扫码           | weibo_cookie                  |
| douyin     | 扫码           | douyin_cookie + douyin_ms_token |
| xiaohongshu| 扫码           | xhs_cookie                    |
| kuaishou   | 扫码           | kuaishou_profile_dir + kuaishou_cookie |
"""
import json
import os
import shutil
import sys
from dataclasses import dataclass, field, asdict

# 项目根（兼容 src layout 与 flat layout）
def _repo_root():
    pkg_dir = os.path.dirname(os.path.abspath(__file__))  # .../multicrawl 包目录
    parent = os.path.dirname(pkg_dir)
    # src layout：包在 <root>/src/multicrawl；flat layout：包在 <root>/multicrawl
    return os.path.dirname(parent) if os.path.basename(parent) == "src" else parent


ROOT = _repo_root()
DATA_DIR = os.path.join(ROOT, "data")

# 用户数据目录：登录态 + 凭证（使用者自己扫码产生，可删除）
USER_DATA_DIR = os.path.join(os.path.expanduser("~"), ".multicrawl")
CREDENTIALS_FILE = os.path.join(USER_DATA_DIR, "credentials.json")
# 抖音/快手各自独立的持久化登录态目录（旧版曾共用 browser_profile，互删登录态的教训）
BROWSER_PROFILE = os.path.join(USER_DATA_DIR, "browser_profile")   # 历史共享目录，仅作兼容保留
DOUYIN_PROFILE = os.path.join(USER_DATA_DIR, "douyin_profile")
KUAISHOU_PROFILE = os.path.join(USER_DATA_DIR, "kuaishou_profile")

# 小红书签名库 Spider_XHS：从 GitHub 获取（git clone），不写死本地路径。
# 查找顺序：环境变量 SPIDER_XHS_DIR → 项目同级 Spider_XHS 目录（git clone 默认落点）。
SPIDER_XHS_REPO = "https://github.com/cv-cat/Spider_XHS.git"
SPIDER_XHS_DIR = os.environ.get("SPIDER_XHS_DIR") or os.path.abspath(
    os.path.join(ROOT, "..", "Spider_XHS"))

# MediaCrawler 候选项：从 GitHub 获取（git clone），不写死本地路径。
# 查找顺序：环境变量 MEDIACRAWLER_DIR → 项目同级 MediaCrawler 目录（git clone 默认落点）。
MEDIACRAWLER_REPO = "https://github.com/NanmiCoder/MediaCrawler.git"
MEDIACRAWLER_DIR = os.environ.get("MEDIACRAWLER_DIR") or os.path.abspath(
    os.path.join(ROOT, "..", "MediaCrawler"))

# 浏览器 channel（推荐 msedge；可用环境变量 MULTICRAWL_BROWSER_CHANNEL 覆盖）
BROWSER_CHANNEL = os.environ.get("MULTICRAWL_BROWSER_CHANNEL") or "msedge"

# node 可执行目录（小红书签名 JS 用 node 跑）：环境变量优先，其次探测 dsh runtime（推荐编码地点，通配符）
NODE_BIN = os.environ.get("MULTICRAWL_NODE_BIN") or ""

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


@dataclass
class Credentials:
    """登录凭证集合。所有字段可选，缺失时对应平台会抛明确错误并提示扫码登录。"""
    zhihu_cookie: str = ""
    weibo_cookie: str = ""
    xhs_cookie: str = ""
    douyin_cookie: str = ""
    douyin_ms_token: str = ""
    # 快手二选一：Playwright 持久化登录态目录，或直接给 Cookie 串
    kuaishou_profile_dir: str = ""
    kuaishou_cookie: str = ""
    # 登录态失效标记：{平台: 原因}。采集时确认登录态过期 → 清空凭证并记于此，
    # 供 UI 显示「登录过期」而非「未登录」；重新扫码登录后自动清除。
    expired: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)  # 预留扩展，当前未使用

    def __post_init__(self):
        if not isinstance(self.expired, dict):
            self.expired = {}

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        from dataclasses import fields
        d = d or {}
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})

    @classmethod
    def from_env(cls, env=None):
        """从环境变量读取（仍是使用者自己提供凭证）。"""
        env = os.environ if env is None else env
        return cls(
            zhihu_cookie=env.get("MULTICRAWL_ZHIHU_COOKIE", ""),
            weibo_cookie=env.get("MULTICRAWL_WEIBO_COOKIE", ""),
            xhs_cookie=env.get("MULTICRAWL_XHS_COOKIE", ""),
            douyin_cookie=env.get("MULTICRAWL_DOUYIN_COOKIE", ""),
            douyin_ms_token=env.get("MULTICRAWL_DOUYIN_MSTOKEN", ""),
            kuaishou_profile_dir=env.get("MULTICRAWL_KUAISHOU_PROFILE", ""),
            kuaishou_cookie=env.get("MULTICRAWL_KUAISHOU_COOKIE", ""),
        )


def log(msg):
    """写 stderr 的诊断日志（避免污染 CLI 的 stdout JSON 行协议）。"""
    print(msg, file=sys.stderr, flush=True)


def save_credentials(creds):
    """把凭证保存到用户目录（扫码登录成功后调用）。"""
    _ensure_user_dir()
    data = creds.to_dict() if isinstance(creds, Credentials) else creds
    with open(CREDENTIALS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return CREDENTIALS_FILE


def _ensure_user_dir():
    """建用户数据目录并尽量收紧权限。

    Windows 上不能用 ``os.makedirs(mode=0o700)``：Python 会把 0o700 翻译成
    「仅 owner/SYSTEM/Administrators」的受保护 DACL 并丢弃继承 ACE。在低完整性
    沙箱令牌（DSH workspace-write、AppContainer、受限服务账号）下，这会把沙箱
    自己的写权限挤掉——目录建成却写不进凭证文件，登录直接报 PermissionError。
    做法：先按默认 mode 建目录（继承父 ACL），再对**已存在**目录做 chmod 收紧；
    chmod 在 Windows 上只影响只读位、不重写 DACL，失败则忽略。POSIX 上 chmod
    仍真实生效，安全语义不变。
    """
    os.makedirs(USER_DATA_DIR, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(USER_DATA_DIR, 0o700)
        except OSError:
            pass


def load_credentials():
    """从用户目录读取已保存的凭证；无则返回空 Credentials。"""
    if os.path.exists(CREDENTIALS_FILE):
        try:
            with open(CREDENTIALS_FILE, encoding="utf-8") as f:
                return Credentials.from_dict(json.load(f))
        except Exception:
            return Credentials()
    return Credentials()


def get_cred(credentials, name):
    """从 Credentials 对象或 dict 中取一项凭证。"""
    if credentials is None:
        return None
    if isinstance(credentials, dict):
        return credentials.get(name)
    return getattr(credentials, name, None)


def ensure_node():
    """确保 node 在 PATH（小红书签名需要）；返回 node 是否可用。

    查找顺序：PATH → 环境变量 MULTICRAWL_NODE_BIN → dsh runtime（推荐编码地点，通配符）。
    """
    if shutil.which("node"):
        return True
    candidates = []
    if NODE_BIN:
        candidates.append(NODE_BIN)
    if os.environ.get("MULTICRAWL_NODE_SCAN_DSH", "1") == "1":
        runtimes = os.path.join(os.path.expanduser("~"), ".dsh", "dsh-runtimes")
        if os.path.isdir(runtimes):
            for rt in os.listdir(runtimes):
                candidates.append(os.path.join(runtimes, rt, "dependencies", "node", "bin"))
    for c in candidates:
        if os.path.isdir(c):
            os.environ["PATH"] = c + os.pathsep + os.environ.get("PATH", "")
            if shutil.which("node"):
                return True
    return False


def ensure_playwright_node():
    """为 Playwright 选择一个「工作区外」的 node（DSH 沙箱兼容）。

    沙箱会把工作区（如 C:\\code）下的可执行文件降为 Low Integrity；Playwright
    自带的 node 若位于工作区内（例如依赖装在 C:\\code\\multicrawl-deps）会被降级，
    导致 Chromium 无法在用户目录（Medium IL）创建 ProcessSingleton，报
    "Lock file can not be created! Error code: 5"。

    仅当 Playwright 默认 node 落在本仓库或 MULTICRAWL_DEPS_DIR 内时才替换，候选顺序：
    MULTICRAWL_PLAYWRIGHT_NODE → PATH 中的 node → %ProgramFiles%\\nodejs\\node.exe；
    命中后设置 PLAYWRIGHT_NODEJS_PATH。常规安装（node 在 site-packages 下）不做改动。
    """
    if os.environ.get("PLAYWRIGHT_NODEJS_PATH"):
        return os.environ["PLAYWRIGHT_NODEJS_PATH"]
    try:
        from playwright._impl._driver import compute_driver_executable

        default_node = compute_driver_executable()[0] or ""
    except Exception:  # noqa: BLE001
        return ""
    if not default_node:
        return ""
    blocked = []
    root = _repo_root()
    if root:
        blocked.append(root)
    # playwright 包所在顶层目录（例如依赖装在 C:\\code\\multicrawl-deps 时，
    # driver node 就在其子目录，同样会被沙箱降级）——直接由包位置推断，无需环境变量
    try:
        import playwright

        pkg_dir = os.path.dirname(os.path.abspath(playwright.__file__))  # .../playwright
        blocked.append(os.path.dirname(pkg_dir))                        # .../multicrawl-deps
    except Exception:  # noqa: BLE001
        pass
    deps = os.environ.get("MULTICRAWL_DEPS_DIR") or ""
    if deps:
        blocked.append(os.path.abspath(deps))
    # dsh runtime 目录（~/.dsh/dsh-runtimes/*/dependencies/node）同样受沙箱降级影响
    blocked.append(os.path.join(os.path.expanduser("~"), ".dsh"))
    if not blocked:
        return ""

    def _inside(path, base):
        try:
            return os.path.commonpath([os.path.abspath(path), base]) == base
        except ValueError:
            return False

    if not any(_inside(default_node, base) for base in blocked):
        return ""  # 默认 node 不在沙箱工作区，不会被降级，无需替换

    candidates = []
    env_bin = os.environ.get("MULTICRAWL_PLAYWRIGHT_NODE") or ""
    if env_bin:
        candidates.append(env_bin)
    which = shutil.which("node")
    if which:
        candidates.append(which)
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            candidates.append(os.path.join(base, "nodejs", "node.exe"))
    seen = set()
    for cand in candidates:
        if not cand:
            continue
        path = os.path.abspath(cand)
        key = path.lower()
        if key in seen or not os.path.isfile(path):
            continue
        seen.add(key)
        if any(_inside(path, base) for base in blocked):
            continue  # 工作区内的 node 在沙箱下为 Low IL，不可用
        os.environ["PLAYWRIGHT_NODEJS_PATH"] = path
        return path
    return ""
