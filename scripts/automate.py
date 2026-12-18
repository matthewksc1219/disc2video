#!/usr/bin/env python3
"""DiscToVideo 一鍵自動化流水線：一條指令完成
測試 → 三語檢查 → 密鑰/私隱掃描 → 打包本機版 → SHA-256 → manifest → 合併報告。

用法：
  python3 scripts/automate.py              # 全部步驟
  python3 scripts/automate.py --skip-tests # 跳過測試（只掃描+打包+報告）
  python3 scripts/automate.py --no-package # 唔打包
報告寫去 dist/automate-report.md，manifest 寫去 dist/manifest.json。
任何一步失敗即停並喺報告講明，唔會扮成功。
"""
from __future__ import annotations
import argparse, hashlib, json, re, subprocess, sys, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"

SECRET_PATTERNS = [
    (r"ghp_[A-Za-z0-9]{20,}", "GitHub token"),
    (r"github_pat_[A-Za-z0-9_]{20,}", "GitHub PAT"),
    (r"sk-[A-Za-z0-9]{20,}", "API key"),
    (r"AKIA[0-9A-Z]{16}", "AWS access key"),
    (r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----", "private key"),
    (r"(?i)(password|passwd|api[_-]?key|secret)\s*[:=]\s*['\"][^'\"]{8,}['\"]", "hardcoded secret"),
]
SKIP_DIRS = {".git", "__pycache__", "dist", "bundled-tools"}
SKIP_FILES = {"upload_to_github.sh"}
TEXT_EXTS = {".py", ".md", ".txt", ".yml", ".yaml", ".json", ".iss", ".bat",
             ".sh", ".command", ".spec", ".gitignore", ""}

def scan_secrets() -> list[str]:
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.name in SKIP_FILES or p.suffix.lower() not in TEXT_EXTS:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pat, label in SECRET_PATTERNS:
            if re.search(pat, text):
                hits.append(f"{p.relative_to(ROOT)}：疑似 {label}")
    return hits

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def run_step(name: str, cmd: list[str], results: list) -> bool:
    print(f"▶ {name}：{' '.join(cmd)}")
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
    results.append({"step": name, "ok": r.returncode == 0, "tail": tail})
    print(("  ✓ " if r.returncode == 0 else "  ✗ ") + (tail[-1] if tail else ""))
    return r.returncode == 0

def package() -> Path:
    DIST.mkdir(exist_ok=True)
    version = re.search(r'VERSION = "([^"]+)"',
                        (ROOT / "disc_to_video.py").read_text(encoding="utf-8")).group(1)
    out = DIST / f"DiscToVideo-v{version}-source.zip"
    include = ["disc_to_video.py", "README.md", "用戶手冊.md", "CHANGELOG.md",
               "LICENSE_EULA.md", "PRIVACY.md", "啟動_Windows.bat",
               "啟動_Mac.command", "docs", "packaging", "scripts", "tests",
               "licenses", "tools"]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in include:
            p = ROOT / item
            if p.is_file():
                z.write(p, item)
            elif p.is_dir():
                for f in sorted(p.rglob("*")):
                    if f.is_file() and "__pycache__" not in f.parts \
                            and f.suffix.lower() not in (".png", ".ico"):
                        z.write(f, str(f.relative_to(ROOT)))
    return out

def main() -> int:
    ap = argparse.ArgumentParser(description="DiscToVideo 一鍵自動化流水線")
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--no-package", action="store_true")
    args = ap.parse_args()
    DIST.mkdir(exist_ok=True)
    results, ok = [], True
    if not args.skip_tests:
        ok = run_step("自動化測試", [sys.executable, "tests/test_disc_to_video.py"],
                      results) and ok
    ok = run_step("三語檢查", [sys.executable, "disc_to_video.py", "--check-i18n"],
                  results) and ok
    hits = scan_secrets()
    results.append({"step": "密鑰/私隱掃描", "ok": not hits,
                    "tail": hits or ["無發現疑似密鑰"]})
    print(("  ✓ " if not hits else "  ✗ ") + "密鑰/私隱掃描"
          + ("" if not hits else "：" + "；".join(hits)))
    ok = ok and not hits
    artifacts = []
    if ok and not args.no_package:
        pkg = package()
        artifacts.append({"file": pkg.name, "bytes": pkg.stat().st_size,
                          "sha256": sha256(pkg)})
        results.append({"step": "打包本機版", "ok": True,
                        "tail": [f"{pkg.name}（{pkg.stat().st_size//1024} KB）"]})
    manifest = {"ok": ok, "steps": results, "artifacts": artifacts}
    (DIST / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# DiscToVideo 自動化流水線合併報告", "",
             f"結果：{'全部通過 ✓' if ok else '有步驟失敗 ✗（見下）'}", ""]
    for r in results:
        lines.append(f"- {'✓' if r['ok'] else '✗'} {r['step']}"
                     + (f"：{r['tail'][-1]}" if r["tail"] else ""))
    for a in artifacts:
        lines.append(f"- 成品 {a['file']}（{a['bytes']} bytes）SHA-256 `{a['sha256']}`")
    lines += ["", "下一步：上載 GitHub（密鑰掃描乾淨先推）；"
              "workflow 打包等 Kenny 開電腦手動放一次。"]
    (DIST / "automate-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n合併報告：{DIST / 'automate-report.md'}")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
