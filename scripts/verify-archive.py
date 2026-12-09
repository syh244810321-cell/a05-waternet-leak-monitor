# -*- coding: utf-8 -*-
"""
归档包可恢复性验证 —— 配套 scripts/pack-archive.py

用法:
    python scripts/verify-archive.py                     验证 D:\\waibao\\_archive 下最新的 Web 端包
    python scripts/verify-archive.py <path.zip>          验证指定包（按包内目录名自动判 profile）
    python scripts/verify-archive.py <path.zip> --profile app

归档不验证等于没归档。本脚本查三件事:
    1. zip 能不能打开、CRC 有没有损坏
    2. 缺了就跑不起来的关键文件在不在（引擎 exe/DLL、脚本、SQL、配置）
    3. 该排除的东西有没有漏进来（漏了说明排除规则写松了）

⚠️ 判据按「路径段」匹配，不用子串 —— 否则 java-backend/target 会误命中
   历史备份里的 xxx/java-backend/target/...
"""
import argparse
import glob
import os
import sys
import zipfile

DEFAULT_DIR = r"D:\waibao\_archive"

PROFILES = {
    "web": dict(
        prefix="waternet-monitor-system/",
        critical=[
            "README.md", "start-background.bat", "start-local.ps1", "stop-all.ps1",
            "rebuild_database.sql", "seed.sql", "ARCHIVE-README.txt",
            "演示前检查清单.md",
            "cpp-engine/build/waternet_engine.exe", "cpp-engine/build/libpq.dll",
            "cpp-engine/build/libzmq.dll", "cpp-engine/build/libpqxx.dll",
            "cpp-engine/build/config/engine.env",
            "scripts/pack-archive.py", "scripts/rebuild-backend.ps1",
            "scripts/pg-rescue.bat", "scripts/check_stack.py",
            "java-backend/pom.xml",
            "java-backend/src/main/resources/application-dev.yml",
            "vue-frontend/package.json", "vue-frontend/src/main.ts",
            "vue-frontend/public/models/3dtiles/pipes_color.b3dm",
            "ai-python/pyproject.toml", "ai-python/uv.lock",
            "IOT-Simulate/sim_config.py",
        ],
        # 目录名：出现在路径任意一段就算泄漏
        no_segments=("node_modules", ".venv", "__pycache__", ".pytest_cache",
                     ".workbuddy-ai", ".workbuddy", "service-logs", ".git"),
        no_prefixes=("java-backend/target", "vue-frontend/dist"),
        no_basenames=("acoustic-frames.jsonl",),
    ),
    "app": dict(
        prefix="app/",
        critical=[
            "pages.json", "manifest.json", "main.js", "App.vue", "uni.scss",
            "common/api.js", "common/device-kind.js",
            "pages/home/home.vue", "pages/gis/gis.vue", "pages/order/order.vue",
            "pages/login/login.vue", "pages/me/me.vue",
            "hybrid/html/gis-map.html",
            "ARCHIVE-README.txt",
        ],
        no_segments=("unpackage", "node_modules", ".workbuddy", ".hbuilderx",
                     "__pycache__", ".git"),
        no_prefixes=(),
        no_basenames=(),
    ),
}


def pick_profile(names):
    """按包内顶层目录名自动判 profile"""
    tops = set(n.split("/")[0] for n in names if "/" in n)
    if any(t == "app" for t in tops):
        return "app"
    return "web"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default=None)
    ap.add_argument("--profile", choices=sorted(PROFILES), default=None)
    args = ap.parse_args()

    if args.path:
        path = args.path
    else:
        cands = (glob.glob(os.path.join(DEFAULT_DIR, "WaterNet-main-*.zip"))
                 + glob.glob(os.path.join(DEFAULT_DIR, "*web*.zip"))
                 + glob.glob(os.path.join(DEFAULT_DIR, "*网页*.zip")))
        if not cands:
            print("找不到归档包，请指定路径")
            sys.exit(1)
        path = max(cands, key=os.path.getmtime)

    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        prof_name = args.profile or pick_profile(names)
        prof = PROFILES[prof_name]
        PREFIX = prof["prefix"]
        CRITICAL = prof["critical"]
        NO_SEGMENTS = prof["no_segments"]
        NO_PREFIXES = prof["no_prefixes"]
        NO_BASENAMES = prof["no_basenames"]

        print("=" * 76)
        print("归档包验证: %s" % path)
        print("判为 profile: %s" % prof_name)
        print("=" * 76)
        print("条目总数: %d" % len(names))
        print("档案体积: %.1f MB" % (os.path.getsize(path) / 1048576))

        bad = z.testzip()
        print("CRC 校验: %s" % ("通过，无损坏条目" if bad is None else "损坏 -> " + bad))

        rel = [n[len(PREFIX):] for n in names if n.startswith(PREFIX)]
        relset = set(rel)
        has_git = any(r.split("/")[0] == ".git" for r in rel)

        # 关键文件：含 .git 才把 .git/HEAD 计入
        crit = list(CRITICAL)
        if has_git:
            crit.append(".git/HEAD")
        ok = sum(1 for c in crit
                 if c in relset or any(r.startswith(c + "/") for r in relset))
        print("\n关键文件: %d / %d%s" % (ok, len(crit),
                                        "" if has_git else "  （不含 .git，已跳过该项）"))
        for c in crit:
            hit = c in relset or any(r.startswith(c + "/") for r in relset)
            if not hit:
                print("  [缺失] %s" % c)

        print("\n排除项泄漏检查:")
        leaked = 0
        for seg in NO_SEGMENTS:
            hits = [r for r in rel if seg in r.split("/")[:-1]]
            if hits:
                leaked += 1
                print("  [泄漏] 目录名 %-16s %d 条  例: %s" % (seg, len(hits), hits[0]))
        for p in NO_PREFIXES:
            hits = [r for r in rel if r == p or r.startswith(p + "/")]
            if hits:
                leaked += 1
                print("  [泄漏] 路径   %-16s %d 条  例: %s" % (p, len(hits), hits[0]))
        for b in NO_BASENAMES:
            hits = [r for r in rel if r.split("/")[-1] == b
                    or r.split("/")[-1].endswith("-" + b)]
            if hits:
                leaked += 1
                print("  [泄漏] 文件名 %-16s %d 条  例: %s" % (b, len(hits), hits[0]))
        if not leaked:
            print("  [通过] 无泄漏")

        blocks = {}
        for n in names:
            parts = n.split("/")
            if len(parts) < 2 or n.endswith("ARCHIVE-README.txt"):
                continue
            key = parts[1] if parts[1] else "(根目录)"
            blocks[key] = blocks.get(key, 0) + z.getinfo(n).file_size
        print("\n包内顶层条目（原始体积）:")
        for k, v in sorted(blocks.items(), key=lambda x: -x[1])[:12]:
            print("   %8.2f MB  %s" % (v / 1048576, k))

        print("=" * 76)
        print("结论: %s" % ("可以归档" if bad is None and ok == len(crit)
                            and not leaked else "有问题，见上方标记"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
