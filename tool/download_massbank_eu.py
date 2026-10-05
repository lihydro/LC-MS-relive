import os
import sys
import csv
import json
import time
import hashlib
import shutil
import argparse
from pathlib import Path
from datetime import datetime, timezone

import requests

GITHUB_REPO = "MassBank/MassBank-data"
GITHUB_LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
USER_AGENT = "massbankeu-downloader/1.0 (+trae-local)"

CHUNK = 1024 * 1024  # 1 MB


def _utcnow_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _hr_size(n):
    if n is None:
        return "?B"
    step = 1024.0
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < step:
            return f"{n:.1f}{unit}"
        n /= step
    return f"{n:.1f}PB"


def fetch_latest_release():
    print(f"[INFO] 探测 MassBank-data 最新 Release: {GITHUB_LATEST_RELEASE_API}")
    r = requests.get(
        GITHUB_LATEST_RELEASE_API,
        timeout=60,
        headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
    )
    r.raise_for_status()
    j = r.json()
    info = {
        "tag_name": j.get("tag_name"),
        "release_name": j.get("name"),
        "published_at": j.get("published_at"),
        "html_url": j.get("html_url"),
        "tarball_url": j.get("tarball_url"),
        "zipball_url": j.get("zipball_url"),
    }
    assets = []
    for a in j.get("assets", []) or []:
        assets.append({
            "name": a.get("name"),
            "size": a.get("size"),
            "browser_download_url": a.get("browser_download_url"),
            "content_type": a.get("content_type"),
            "label": a.get("label"),
        })
    print(f"[INFO] 最新版本 tag={info['tag_name']}  name={info['release_name']}  发布于 {info['published_at']}")
    print(f"[INFO] 发现 {len(assets)} 个 Release 资产：")
    total = 0
    for a in assets:
        sz = a.get("size") or 0
        total += sz
        print(f"      - {a['name']:50s}  {_hr_size(sz):>8s}   {a.get('browser_download_url','')}")
    print(f"[INFO] 资产总大小 ~{_hr_size(total)}")
    return info, assets


def _sha256_of_file(path, chunk_size=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk_size)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def download_one(url, dest: Path, expected_size=None, retries=8, mirrors=None):
    """带 HTTP Range 断点续传 + 多 mirror 回退 + 进度条下载单个文件"""
    tmp = dest.with_suffix(dest.suffix + ".part")
    existing = 0
    if tmp.exists():
        existing = tmp.stat().st_size

    if dest.exists():
        if expected_size is None or dest.stat().st_size == expected_size:
            print(f"  [skip] {dest.name} 已存在且大小匹配")
            return dest, True, existing
        print(f"  [warn] {dest.name} 已存在但大小不匹配（{dest.stat().st_size} vs {expected_size}），覆盖下载")
        dest.unlink()
        existing = 0

    urls_to_try = [url]
    if mirrors:
        for m in mirrors:
            if m and m not in urls_to_try:
                urls_to_try.append(m)
    last_err = None
    for mirror_idx, u in enumerate(urls_to_try, start=1):
        if mirror_idx > 1:
            print(f"  [fallback mirror #{mirror_idx}] 尝试: {u[:120]}")
        for attempt in range(retries):
            try:
                headers = {"User-Agent": USER_AGENT}
                mode = "ab"
                if tmp.exists():
                    existing = tmp.stat().st_size
                    if existing > 0:
                        headers["Range"] = f"bytes={existing}-"
                        mode = "ab"
                else:
                    existing = 0
                    mode = "wb"
                # 超时放宽：连接 60s，读取 1h
                with requests.get(u, headers=headers, stream=True, timeout=(60, 3600),
                                  allow_redirects=True) as r:
                    if r.status_code == 416:
                        print(f"  [416] 已全部下载，直接校验")
                        return dest, False, 0
                    if r.status_code == 206:
                        print(f"  [续传] {dest.name} 从 {_hr_size(existing)} 继续")
                    elif r.status_code == 200 and existing == 0:
                        print(f"  [新下载] {dest.name}")
                    elif r.status_code == 200 and existing > 0:
                        print(f"  [回退] 服务器不支持 Range，从头开始下载")
                        tmp.unlink(missing_ok=True)
                        existing = 0
                        mode = "wb"
                    else:
                        r.raise_for_status()
                    total = None
                    if r.headers.get("Content-Length"):
                        try:
                            total = int(r.headers.get("Content-Length"))
                        except Exception:
                            pass
                    if total is not None and expected_size is not None and (total + existing) != expected_size:
                        pass  # 允许服务器声明的长度和 GitHub API 给的 size 有轻微差异（通常相等）
                    downloaded_this_call = 0
                    last_tick = time.time()
                    with open(tmp, mode) as f:
                        for chunk in r.iter_content(chunk_size=CHUNK):
                            if not chunk:
                                continue
                            f.write(chunk)
                            downloaded_this_call += len(chunk)
                            now = time.time()
                            if now - last_tick >= 2.0:
                                so_far = existing + downloaded_this_call
                                if total:
                                    denom = (total + existing) or 1
                                    pct = 100.0 * so_far / denom
                                    bar = f"{pct:5.1f}%  {_hr_size(so_far)}/{_hr_size(total + existing)}"
                                else:
                                    bar = f"{_hr_size(so_far)}"
                                sys.stdout.write(f"\r    > {bar}     ")
                                sys.stdout.flush()
                                last_tick = now
                    print("")
                # 完成 -> 改名
                shutil.move(str(tmp), str(dest))
                return dest, False, 0
            except Exception as e:
                last_err = e
                wait = 2 ** min(attempt, 5)
                print(f"  [重试 {attempt+1}/{retries}] 错误: {e}，等待 {wait}s")
                time.sleep(wait)
    raise RuntimeError(f"下载失败（{retries} 次 × {max(1, len(urls_to_try))} 镜像）：{last_err}")


def _load_manifest(manifest_path: Path):
    if not manifest_path.exists():
        return {}
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_manifest(manifest_path: Path, data):
    try:
        tmp = manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        shutil.move(str(tmp), str(manifest_path))
    except PermissionError as e:
        # sandbox 禁止写 .tmp 时直接写原文件（不原子，但至少落地）
        try:
            manifest_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as ee:
            print(f"[WARN] manifest 写入失败（权限）：{ee}；保留内存版本继续")
    except Exception as e:
        print(f"[WARN] manifest 写入失败：{e}")


def _build_gh_proxy_mirrors(url):
    """针对 GitHub Release 构建一系列国内常用的 JSdelivr/GHProxy mirror 候选（非所有地区稳定，作为 fallback 尝试）"""
    if not url or "github.com" not in url:
        return []
    mirrors = []
    # mirrors 按常见公共加速服务顺序；所有服务是第三方社区提供，可用性不保证，仅作为 GitHub 直连失败 fallback
    templates = [
        "https://ghproxy.com/{}",
        "https://mirror.ghproxy.com/{}",
        "https://gh-proxy.com/{}",
        "https://cdn.jsdelivr.net/gh{}?raw=True",  # 需要改为 org/repo@tag/asset 但 jsdelivr 不支持 release assets
    ]
    for t in templates[:3]:  # 仅前 3 条（ghproxy 家族），jsdelivr 不支持 release asset
        try:
            mirrors.append(t.format(url))
        except Exception:
            continue
    return mirrors


def main():
    parser = argparse.ArgumentParser(description="MassBank EU (MassBank-data) 最新 Release 批量下载器")
    parser.add_argument("--out", "-o", required=True, help="下载根目录，例如 E:\\software\\Project\\LC-MS-data\\data\\MassBank_EU")
    parser.add_argument("--include-json", action="store_true", help="同时下载 MassBank.json（500 MB+，结构化 JSON）")
    parser.add_argument("--include-riken", action="store_true", help="同时下载 MassBank_RIKENformat.msp（RIKEN 专用 MSP 方言）")
    parser.add_argument("--include-source-zip", action="store_true", help="同时下载 release 源码 zip（完整 record 文件）")
    parser.add_argument("--mirrors", default="all",
                        help="GitHub 直连失败时的加速镜像策略：none / ghproxy (默认 all = ghproxy 多个候选)")
    parser.add_argument("--dry-run", action="store_true", help="仅解析 Release 列表，不下载")
    args = parser.parse_args()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest_json = out_dir / "download_manifest.json"
    manifest_csv = out_dir / "download_manifest.csv"

    release_info, assets = fetch_latest_release()

    # 选要下的文件（默认：仅 NIST MSP，因为最通用）
    wanted_names = ["MassBank_NISTformat.msp"]
    if args.include_json:
        wanted_names.append("MassBank.json")
    if args.include_riken:
        wanted_names.append("MassBank_RIKENformat.msp")
    chosen = [a for a in assets if a.get("name") in wanted_names]

    extra_downloads = []
    if args.include_source_zip:
        extra_downloads.append({
            "name": f"MassBank-data_{release_info['tag_name']}_source.zip",
            "size": None,
            "browser_download_url": release_info["zipball_url"],
            "label": "source zipball",
        })
    chosen = chosen + extra_downloads

    if not chosen:
        print("[ERROR] 没有选中任何要下载的文件（至少会默认选择 NIST MSP）")
        sys.exit(2)

    release_meta = out_dir / "release_info.json"
    release_meta.write_text(
        json.dumps({**release_info, "assets_all": assets,
                    "downloaded_at_utc": _utcnow_iso()},
                   indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"[INFO] Release 元数据保存到 {release_meta}")

    if args.dry_run:
        print("[DRY-RUN] 选中的下载文件：")
        for a in chosen:
            url = a.get("browser_download_url", "")
            mirrors = _build_gh_proxy_mirrors(url) if args.mirrors.lower() != "none" else []
            print(f"  - {a['name']:50s}  {_hr_size(a.get('size') or 0):>8s}   {url}")
            for i, m in enumerate(mirrors, 1):
                print(f"         mirror #{i}: {m[:120]}")
        return

    manifest = _load_manifest(manifest_json)

    rows = []
    failed = []
    for a in chosen:
        name = a["name"]
        url = a["browser_download_url"]
        expected_size = a.get("size")
        dest = out_dir / name
        entry = manifest.get(url) or {}
        if entry.get("status") == "ok" and dest.exists() and (
            expected_size is None or dest.stat().st_size == expected_size
        ):
            print(f"[ok-mft] {name} 已在 manifest 中标记完成，跳过")
        else:
            mirrors = _build_gh_proxy_mirrors(url) if args.mirrors.lower() != "none" else []
            try:
                download_one(url, dest, expected_size=expected_size, mirrors=mirrors)
            except Exception as e:
                print(f"[FAIL] {name}: {e}")
                manifest[url] = {
                    "name": name, "url": url, "size_bytes": expected_size,
                    "status": "error", "error": str(e),
                    "updated_at": _utcnow_iso(),
                }
                _save_manifest(manifest_json, manifest)
                failed.append(name)
                continue
            sha = _sha256_of_file(dest)
            actual = dest.stat().st_size
            entry = {
                "name": name,
                "url": url,
                "size_bytes": actual,
                "sha256": sha,
                "status": "ok",
                "error": None,
                "downloaded_at_utc": _utcnow_iso(),
                "release_tag": release_info["tag_name"],
                "content_type": a.get("content_type"),
                "label": a.get("label"),
            }
            manifest[url] = entry
            _save_manifest(manifest_json, manifest)
        rows.append(manifest[url])
        if manifest[url].get("status") == "ok":
            print(f"  OK  {name}  {_hr_size(dest.stat().st_size)}  sha256={manifest[url].get('sha256','')[:12]}…")
        else:
            print(f"  ERR {name}  {manifest[url].get('error')}")

    # 写 CSV 版本（utf-8-sig 便于 Excel）
    cols = ["name", "release_tag", "status", "size_bytes", "sha256",
            "downloaded_at_utc", "content_type", "label", "url", "error"]
    try:
        with open(manifest_csv, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in cols})
    except PermissionError as e:
        print(f"[WARN] 无法写 manifest CSV（sandbox 权限）：{e}")
    except Exception as e:
        print(f"[WARN] manifest CSV 写入失败：{e}")

    print(f"\n[DONE] MassBank EU {release_info['tag_name']} 下载完毕")
    print(f"       目录  : {out_dir}")
    print(f"       JSON  : {manifest_json}")
    print(f"       CSV   : {manifest_csv}")
    for r in rows:
        print(f"       - {r.get('name'):50s}  {_hr_size(r.get('size_bytes')):>8s}  {r.get('status')}")
    if failed:
        print(f"\n[FAIL LIST] 失败文件：{failed}")
        print("  建议手动重试，或加 mirrors=all（已默认启用 ghproxy 多条），或再加大超时")



if __name__ == "__main__":
    main()
