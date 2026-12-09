# -*- coding: utf-8 -*-
"""
归档打包 —— 支持两套工程：Web 端主仓库 / App 端 uni-app 工程

用法:
    python pack-archive.py                         Web 端常规归档（不含 jar）
    python pack-archive.py --with-jar              Web 端含可运行 jar
    python pack-archive.py --no-git                不带 .git（交付用）
    python pack-archive.py --profile app --root C:\\...\\app
                                                  打 App 端工程
    python pack-archive.py --dest E:\\ --name xxx  指定输出目录 / 文件名

排除规则分三类，缺一不可:
    1. 可重建      node_modules / .venv / target / dist / unpackage 不必带
    2. 零价值      service-logs（java.log 单个 306 MB）/ 各类缓存
    3. 换机即失效  .venv 是 uv trampoline，路径编译进 exe，换机器必坏 —— 带它是负资产

⚠️ 外发交付建议加 --no-git：
    1) .git 历史里躺着改名前的旧标识（HEAD 仍是旧的），与「去 WaterNet 痕迹」的目的相反
    2) .workbuddy 会话笔记含数据库口令等内部信息，交付包一律排除
"""
import argparse
import datetime
import os
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT_WEB = os.path.dirname(HERE)
DEFAULT_DEST = r"D:\waibao\_archive"

# 任意层级都排掉的目录名（踩过一次：只写 ai-python/.venv，漏了 IOT-Simulate/.venv）
COMMON_EXCLUDE_DIRNAMES = frozenset((
    "node_modules", ".venv", "venv", "env",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".vite", ".idea", ".vscode",
    ".workbuddy-ai", ".workbuddy",     # 会话/记忆数据，含口令等内部信息
    "service-logs",
))

PROFILES = {
    "web": dict(
        label="Web 端主仓库",
        exclude_dirnames=COMMON_EXCLUDE_DIRNAMES,
        # 必须限定路径的（target / dist 这种名字太通用，不敢全局排）
        exclude_paths=(
            "java-backend/target",     # 构建产物，mvn package 重建
            "vue-frontend/dist",       # 构建产物，npm run build 重建
        ),
        # 归档里只留告警/真值记录，原始声学帧可重跑生成
        exclude_globs=("acoustic-frames.jsonl",),
        jar_rel="java-backend/target/java-backend-0.1.0.jar",
    ),
    "app": dict(
        label="App 端 uni-app 工程",
        exclude_dirnames=COMMON_EXCLUDE_DIRNAMES | {"unpackage", ".hbuilderx"},
        # unpackage/dist 是 HBuilderX「运行」生成的开发态产物，重跑即得
        exclude_paths=(),
        exclude_globs=(),
        jar_rel=None,
    ),
}

EXCLUDE_EXT = (".pyc", ".pyo", ".log", ".swp", ".swo")

# 已经是压缩格式的，再 deflate 一遍纯属浪费 CPU
STORED_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip", ".gz", ".7z",
              ".rar", ".jar", ".pack", ".idx", ".mp4", ".mov", ".woff", ".woff2")

# 运行时按参数决定；keep() 读这两个
EXCLUDE_DIRNAMES = set()
EXCLUDE_PATHS = ()
EXCLUDE_GLOBS = ()


def norm(p):
    return p.replace("\\", "/")


def keep(rel):
    r = norm(rel)
    parts = r.split("/")
    # 任意层级的目录名命中即排
    for seg in parts[:-1] if len(parts) > 1 else []:
        if seg in EXCLUDE_DIRNAMES:
            return False
    for d in EXCLUDE_PATHS:
        if r == d or r.startswith(d + "/"):
            return False
    base = parts[-1]
    for g in EXCLUDE_GLOBS:
        if base == g or base.endswith("-" + g):
            return False
    return not r.endswith(EXCLUDE_EXT)


def collect(root):
    files = []
    for dp, dn, fn in os.walk(root):
        rd = norm(os.path.relpath(dp, root))
        rd = "" if rd == "." else rd
        dn[:] = [d for d in dn
                 if d not in EXCLUDE_DIRNAMES
                 and keep((rd + "/" + d).lstrip("/"))]
        for f in fn:
            rel = (rd + "/" + f).lstrip("/")
            if keep(rel):
                files.append(rel)
    return files


def git(root, *args):
    try:
        out = subprocess.run(["git", "-C", root] + list(args),
                             capture_output=True, text=True, timeout=30)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def build_manifest(prof, root, with_jar, with_git, n_dirty, dirty_text):
    warn = ""
    if n_dirty and with_git:
        warn = (
            "\n" + "!" * 74 + "\n"
            "!!  警告：打包时工作区有 %d 处未提交改动。\n"
            "!!  包里 .git 的历史与文件内容不一致，将来恢复时分不清哪版是最终稿。\n"
            "!!  建议先 git commit 再重新打包。\n" % n_dirty
            + "!" * 74 + "\n"
        )
        warn += "\n未提交改动清单：\n" + dirty_text + "\n"

    title = ("智慧供水管网管理系统 —— Web 端源码包" if prof == "web"
             else "智慧供水管网管理系统 —— App 端源码包")
    head = git(root, "rev-parse", "--short", "HEAD")
    git_lines = ""
    if head:
        git_lines = ("Git 提交    : %s  %s\n"
                     "工作区      : %s\n"
                     % (head, git(root, "log", "-1", "--pretty=%ci %s"),
                        ("有 %d 处未提交改动" % n_dirty) if n_dirty else "干净"))
    jar_line = "是" if with_jar else ("否" if prof == "web" else "不适用")

    if prof == "web":
        excluded = """  目录名                          重建命令
  ------------------------------  ------------------------------------
  vue-frontend/node_modules/     cd vue-frontend && npm install
  ai-python/.venv/               cd ai-python && uv sync
  IOT-Simulate/.venv/            cd IOT-Simulate && uv sync
  java-backend/target/           cd java-backend && mvn package -DskipTests
  vue-frontend/dist/             cd vue-frontend && npm run build
  local-runtime/service-logs/    日志，无需恢复
  .workbuddy-ai/                 会话数据
  */__pycache__/                 Python 字节码缓存
  local-runtime/**/acoustic-frames.jsonl
                                 原始声学帧（每份 5–11 MB）。演示的告警与真值记录
                                 已保留（ai-alarms / ground-truth / acoustic-locations），
                                 要复现定位过程重跑一次算法即可重新生成。

  ※ .venv 刻意不带：uv 造的 venv 里 Scripts\\python.exe 是 trampoline，
    解释器绝对路径编译进 exe，换机器必然失效，恢复时请重新 uv sync。"""
        steps = """  1. 解压到任意目录
  2. 数据库     : 管理员启 PostgreSQL → psql -f rebuild_database.sql
  3. 前端依赖   : cd vue-frontend && npm install
  4. 后端       : cd java-backend && mvn package -DskipTests
  5. AI 依赖    : cd ai-python && uv sync --native-tls
  6. 启动       : 双击 start-background.bat（日常）
                  或 start-all.bat（改 Java 源码时）

  详细说明见仓库根目录 README.md、演示前检查清单.md、docs/"""
    else:
        excluded = """  目录名                          说明
  ------------------------------  ------------------------------------
  unpackage/                     HBuilderX「运行 / 发行」时自动生成的编译产物
  .hbuilderx/                    IDE 工作区状态
  .workbuddy/                    会话与记忆数据（含内部信息，交付包排除）

  工程内无 node_modules —— uni-app 工程用 HBuilderX 直接打开即可，
  依赖由 HBuilderX 内置编译器处理。"""
        steps = """  1. 解压到任意目录
  2. 用 HBuilderX 打开该目录（文件 → 打开目录）
  3. 运行到浏览器 / 模拟器 / 真机：菜单「运行」
  4. 后端地址只改一处：common/api.js 第 18 行
  5. 改了 hybrid/ 或 pages.json 后，必须「停止后重新运行」才生效

  ※ 工程内禁止写凭据；登录态用后端返回的 token。"""

    cred_note = ("后台的数据库口令是本地演示口令，若对外提供请先改为自己的口令"
                 "（见 java-backend/src/main/resources/application-dev.yml）。"
                 if prof == "web" else
                 "工程内不含任何凭据；后端地址只写在 common/api.js。")

    return """%s
%s

打包时间    : %s
工程类型    : %s（%s）
打包根目录  : %s
解压后目录名: %s/
含 jar      : %s
含 .git     : %s
%s%s
%s
本包不含以下内容（有意排除，可重新生成）
%s

%s

%s
恢复步骤
%s

%s

%s
注意
%s

  ※ %s
  ※ 本包%s，无提交历史。需要历史请另做一份带 .git 的归档。
%s
""" % (
        title, "=" * 74,
        datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        prof, PROFILES[prof]["label"],
        root, os.path.basename(root),
        jar_line,
        "是" if with_git else "否（交付包，不含历史）",
        git_lines, warn,
        "=" * 74,
        "-" * 74, excluded,
        "=" * 74,
        "-" * 74, steps,
        "=" * 74,
        "-" * 74,
        cred_note,
        "不含 .git" if not with_git else "含 .git",
        "=" * 74,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=sorted(PROFILES), default="web")
    ap.add_argument("--root", default=None, help="要打包的根目录（默认 Web 端主仓库）")
    ap.add_argument("--with-jar", action="store_true", help="把可运行 jar 一并打包")
    ap.add_argument("--no-git", dest="no_git", action="store_true",
                    help="排除 .git（交付包；历史里仍含旧标识）")
    ap.add_argument("--dest", default=DEFAULT_DEST, help="输出目录")
    ap.add_argument("--name", default=None, help="zip 文件名（不含扩展名）")
    args = ap.parse_args()

    global EXCLUDE_DIRNAMES, EXCLUDE_PATHS, EXCLUDE_GLOBS
    prof = PROFILES[args.profile]
    EXCLUDE_DIRNAMES = set(prof["exclude_dirnames"])
    EXCLUDE_PATHS = prof["exclude_paths"]
    EXCLUDE_GLOBS = prof["exclude_globs"]
    if args.no_git:
        EXCLUDE_DIRNAMES.add(".git")

    root = os.path.abspath(args.root or DEFAULT_ROOT_WEB)
    if not os.path.isdir(root):
        print("!! 目录不存在：%s" % root)
        return 1

    files = collect(root)
    if args.with_jar:
        jar_rel = prof["jar_rel"]
        if not jar_rel:
            print("!! 该 profile 没有 jar")
            return 1
        if os.path.isfile(os.path.join(root, jar_rel)):
            files.append(jar_rel)
        else:
            print("!! 找不到 jar，请先跑 scripts\\rebuild-backend.bat")
            return 1

    os.makedirs(args.dest, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    tag = "withjar" if args.with_jar else "src"
    stem = args.name or ("WaterNet-main-%s-%s" % (stamp, tag))
    out_path = os.path.join(args.dest, stem + ".zip")

    dirty = git(root, "status", "--porcelain")
    n_dirty = len([l for l in dirty.splitlines() if l.strip()])
    if n_dirty:
        print("")
        print("!" * 70)
        print("  注意：工作区有 %d 处未提交改动" % n_dirty)
        if args.no_git:
            print("  本包不含 .git，文件本身就是最终内容，不受影响。")
        else:
            print("  包里 .git 与文件对不上 —— 建议先 git commit 再打包。")
        print("!" * 70)
        print("")

    prefix = os.path.basename(root) + "/"
    print("打包中 ...  %s  %d 个文件" % (args.profile, len(files)))
    raw = n = 0
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for rel in files:
            full = os.path.join(root, rel)
            if not os.path.isfile(full):
                continue
            ct = (zipfile.ZIP_STORED
                  if rel.lower().endswith(STORED_EXT) else zipfile.ZIP_DEFLATED)
            try:
                z.write(full, prefix + rel, compress_type=ct)
            except OSError as e:
                print("  跳过 %s (%s)" % (rel, e))
                continue
            raw += os.path.getsize(full)
            n += 1
        z.writestr(prefix + "ARCHIVE-README.txt",
                   build_manifest(args.profile, root, args.with_jar,
                                  not args.no_git, n_dirty, dirty))

    packed = os.path.getsize(out_path)
    print("-" * 70)
    print("完成    : %s" % out_path)
    print("文件数  : %d" % n)
    print("原始    : %.1f MB" % (raw / 1048576))
    print("压缩后  : %.1f MB" % (packed / 1048576))
    print("-" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
