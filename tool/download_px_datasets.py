import os
import sys
import csv
import json
import time
import re
import hashlib
from pathlib import Path
from urllib.request import urlopen, Request, urlretrieve
from urllib.parse import urlparse

import requests

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

DEFAULT_CSV = Path(r"E:\software\Project\LC-MS-data\px_massspec_datasets.csv")
DEFAULT_OUT_DIR = Path(r"E:\software\Project\LC-MS-data\data")

RAW_EXTS = {"raw", "mzml", "mzxml", "mgf", "wiff", "d", "t2d", "raw_old", "zip"}

DEFAULT_MAX_WORKERS = 2
DEFAULT_CHUNK = 1024 * 1024  # 1 MB


def _http_get_json(url, timeout=30, retries=3):
    last = None
    for i in range(retries):
        try:
            r = requests.get(url, timeout=timeout, headers={"Accept": "application/json",
                                                            "User-Agent": "px-downloader/1.0"})
            if r.status_code == 200:
                return r.json()
            last = RuntimeError(f"HTTP {r.status_code} for {url}")
        except Exception as e:
            last = e
        time.sleep(1 + i)
    raise last


def _http_get_text(url, timeout=30, retries=3, max_bytes=512 * 1024):
    last = None
    for i in range(retries):
        try:
            req = Request(url, headers={"User-Agent": "px-downloader/1.0"})
            with urlopen(req, timeout=timeout) as r:
                data = r.read(max_bytes).decode("utf-8", errors="ignore")
                return data
        except Exception as e:
            last = e
        time.sleep(1 + i)
    raise last


def _sha256_of_file(path, chunk_size=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk_size)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ---------------- Repository-Specific Resolvers ----------------

def resolve_pride(pxd):
    """
    通过 PRIDE v3 /projects/{id}/files 分页 API 获取 download URL 列表。
    返回 list of dict: {"name":..., "url":..., "size":?, "repository":"PRIDE", "pxd":pxd}
    """
    out = []
    page = 0
    page_size = 100
    while True:
        url = (
            f"https://www.ebi.ac.uk/pride/ws/archive/v3/projects/{pxd}"
            f"/files?pageSize={page_size}&page={page}"
        )
        j = _http_get_json(url)
        items = None
        if isinstance(j, list):
            items = j
        elif isinstance(j, dict):
            for k in ("files", "_embedded", "page"):
                if k not in j:
                    continue
                v = j[k]
                if isinstance(v, list):
                    items = v
                    break
                if isinstance(v, dict):
                    for kk in ("files",):
                        if kk in v and isinstance(v[kk], list):
                            items = v[kk]
                            break
                    if items is not None:
                        break
        if not items:
            break
        got = 0
        for it in items:
            if not isinstance(it, dict):
                continue
            got += 1
            name = it.get("fileName") or it.get("name") or ""
            if not name:
                continue
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            if ext not in RAW_EXTS and ".raw" not in name.lower():
                continue
            links = it.get("_links") or {}
            dl = None
            if isinstance(links, dict):
                d = links.get("download")
                if isinstance(d, dict):
                    dl = d.get("href")
                elif isinstance(d, str):
                    dl = d
            if not dl:
                dl = it.get("publicFileDownloadLink")
            if not dl:
                continue
            out.append({
                "name": name,
                "url": dl,
                "size": it.get("fileSizeBytes") or it.get("size") or None,
                "repository": "PRIDE",
                "pxd": pxd,
                "accession": pxd,
            })
        if got < page_size:
            break
        page += 1
    return out


def resolve_px_xml(pxd, hosting=None):
    """
    兜底解析器: 用 ProteomeXchange GetDataset XML 提取 FTP URI。
    返回: {"ftp_root": str or None, "file_uris": [...], "hosting": str or None,
           "repo_accession": str (JPST/MSV/PXD... or None)}
    """
    url = f"https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID={pxd}&outputMode=XML&test=no"
    data = _http_get_text(url, max_bytes=200 * 1024)
    hosting_list = re.findall(r'hostingRepository="([^"]+)"', data)
    host = (hosting or hosting_list[0]) if hosting_list else hosting
    all_ftps = re.findall(r'value="(ftp://[^"]+)"', data)
    all_ftps = list(dict.fromkeys(all_ftps))

    # 过滤"看起来是目录"的 FTP 根 vs 具体文件 URI
    ftp_roots = []
    file_uris = []
    for u in all_ftps:
        low = u.lower()
        if re.search(r"\.[a-z0-9]{2,6}$", low):
            file_uris.append(u)
        else:
            ftp_roots.append(u)

    repo_accession = None
    # jPOST: 取 JPST\d{6}
    if host == "jPOST":
        m = re.findall(r"(JPST\d{6})", data)
        if m:
            repo_accession = m[0]
    elif host == "MassIVE":
        m = re.findall(r"(MSV\d{7,9})", data)
        if m:
            repo_accession = m[0]
    elif host == "iProX":
        m = re.findall(r"(IPX\d{6})", data)
        if m:
            repo_accession = m[0]

    return {
        "hosting": host,
        "ftp_roots": ftp_roots,
        "file_uris": file_uris,
        "repo_accession": repo_accession,
    }


def _ftp_listdir_recursive(host, root_path, user="anonymous", passwd="anon@example.com",
                           require_tls=True, max_files=5000, timeout=30):
    """
    列出该 host 下 root_path 下所有文件（递归）。考虑到仓库目录可能很大，设 max_files 截断。
    返回 list[str]  (相对 root_path 的文件路径)
    """
    import ftplib
    cls = ftplib.FTP_TLS if require_tls else ftplib.FTP
    files = []

    def walk(cwd_rel):
        if len(files) >= max_files:
            return
        try:
            ftp.cwd(root_path + "/" + cwd_rel if cwd_rel else root_path)
        except Exception:
            return
        try:
            names = ftp.nlst()
        except Exception:
            return
        subdirs = []
        for nm in names:
            if nm in (".", ".."):
                continue
            cur = (cwd_rel + "/" + nm) if cwd_rel else nm
            # 假设含 "." 且扩展名常见的为文件，否则按目录试一次
            is_file_guess = bool(re.search(r"\.[a-z0-9]{1,8}$", nm.lower()))
            if is_file_guess:
                files.append(cur)
                if len(files) >= max_files:
                    return
            else:
                subdirs.append(cur)
        for sd in subdirs:
            walk(sd)

    try:
        ftp = cls(host, timeout=timeout)
        ftp.login(user, passwd)
        if require_tls:
            try:
                ftp.prot_p()
            except Exception:
                pass
        try:
            walk("")
        finally:
            try:
                ftp.quit()
            except Exception:
                pass
    except Exception as e:
        print(f"    [ftp_list] 警告: 无法列出 {host}{root_path}: {e}")
    return files


def resolve_massive(pxd, px_info, want_raw_only=True):
    """
    MassIVE: 用 PX XML 给出的 ftp://massive-ftp.ucsd.edu/v14/MSVxxxxxxxxx/ 根，
             用 ftplib.FTP_TLS prot_p() 列目录 (或 storage HTTP index 备份)
    """
    out = []
    roots = px_info["ftp_roots"]
    host_set = set()
    for root in roots:
        pr = urlparse(root)
        host_set.add((pr.hostname, pr.path.rstrip("/")))
    # 如果 XML 没有 root 但有 repo_accession，就拼一个
    if not host_set and px_info.get("repo_accession"):
        for host in ("massive-ftp.ucsd.edu", "massive.ucsd.edu"):
            for prefix in ("/v14/", "/v01/", "/"):
                host_set.add((host, prefix.rstrip("/") + "/" + px_info["repo_accession"]))

    # 优先 FTP_TLS
    for host, path in list(host_set)[:6]:
        print(f"    [MassIVE] 尝试列目录 {host}:{path} (TLS)")
        rel_files = _ftp_listdir_recursive(host, path, require_tls=True, max_files=5000)
        if not rel_files:
            print(f"    [MassIVE] 尝试无 TLS 回退")
            rel_files = _ftp_listdir_recursive(host, path, require_tls=False, max_files=5000)
        for rf in rel_files:
            name = os.path.basename(rf)
            low = name.lower()
            if want_raw_only:
                ext = low.rsplit(".", 1)[-1] if "." in low else ""
                if ext not in RAW_EXTS and ".raw" not in low:
                    continue
            url = f"ftp://{host}{path.rstrip('/')}/{rf}"
            out.append({"name": name, "url": url, "size": None,
                        "repository": "MassIVE", "pxd": pxd,
                        "accession": px_info.get("repo_accession") or pxd})
        if out:
            break
    return out


def resolve_jpost(pxd, px_info):
    """
    jPOST: 优先 storage.jpostdb.org HTTP (匿名 HTTPS，直列 dir index)；
           否则 ftp://ftp.jpostdb.org/JPSTxxxxxx/ 列目录。
    """
    out = []
    acc = px_info.get("repo_accession")
    ftp_roots = px_info.get("ftp_roots") or []

    http_candidates = []
    if acc:
        http_candidates.append(f"https://storage.jpostdb.org/{acc}/")
    # ftp_roots 里也能推导出 JPST
    for fr in ftp_roots:
        m = re.search(r"(JPST\d{6})", fr)
        if m:
            http_candidates.append(f"https://storage.jpostdb.org/{m.group(1)}/")
    http_candidates = list(dict.fromkeys(http_candidates))

    http_listing = []
    for hc in http_candidates:
        try:
            html = _http_get_text(hc, max_bytes=2 * 1024 * 1024)
            hrefs = re.findall(r'href="([^"]+)"', html)
            found_any = False
            for h in hrefs:
                if h.startswith("?") or h.startswith("/") or h.endswith("/"):
                    continue
                nm = h.split("/")[-1]
                low = nm.lower()
                ext = low.rsplit(".", 1)[-1] if "." in low else ""
                if ext not in RAW_EXTS and ".raw" not in low:
                    continue
                http_listing.append((nm, hc.rstrip("/") + "/" + h))
                found_any = True
            if found_any:
                break
        except Exception as e:
            print(f"    [jPOST] HTTP listing {hc} 失败: {e}")
    for nm, full_url in http_listing:
        out.append({"name": nm, "url": full_url, "size": None,
                    "repository": "jPOST", "pxd": pxd,
                    "accession": acc or pxd})

    if not out and ftp_roots:
        # 回退 FTP 列目录
        for fr in ftp_roots[:3]:
            pr = urlparse(fr)
            path = pr.path.rstrip("/")
            rel_files = _ftp_listdir_recursive(pr.hostname, path,
                                                require_tls=False, max_files=5000)
            for rf in rel_files:
                nm = os.path.basename(rf)
                low = nm.lower()
                ext = low.rsplit(".", 1)[-1] if "." in low else ""
                if ext not in RAW_EXTS and ".raw" not in low:
                    continue
                out.append({"name": nm,
                            "url": f"ftp://{pr.hostname}{path}/{rf}",
                            "size": None, "repository": "jPOST",
                            "pxd": pxd,
                            "accession": acc or pxd})
            if out:
                break
    return out


def resolve_iprox(pxd, px_info):
    """
    iProX: 优先通过 iProX REST API (iprox.cn) dataset/files 接口获取；
           否则 PX XML 中 FTP/HTTP 根 + 列目录。
    """
    out = []
    # iProX 中文官方文档 API: https://www.iprox.cn/page/wsapi
    # 先查询 dataset detail 获取子项目 / file list URL
    search_url = f"https://www.iprox.cn/api/project/search?keyword={pxd}&pageNum=1&pageSize=10"
    try:
        sj = _http_get_json(search_url, timeout=30)
        dataset_id = None
        data = sj.get("data") if isinstance(sj, dict) else None
        items = []
        if isinstance(data, dict):
            items = data.get("records") or data.get("list") or []
        elif isinstance(data, list):
            items = data
        for it in items:
            acc = (it.get("project") or it.get("accession") or
                   it.get("pxdAccession") or "")
            if pxd.lower() in str(acc).lower():
                dataset_id = it.get("id") or acc
                break
        if dataset_id:
            files_url = f"https://www.iprox.cn/api/project/file/list?projectId={dataset_id}&fileType=raw&pageNum=1&pageSize=200"
            fj = _http_get_json(files_url, timeout=30)
            fdata = fj.get("data") if isinstance(fj, dict) else None
            fitems = []
            if isinstance(fdata, dict):
                fitems = fdata.get("records") or fdata.get("list") or []
            elif isinstance(fdata, list):
                fitems = fdata
            for f in fitems:
                name = f.get("fileName") or f.get("name") or ""
                dl = f.get("downloadUrl") or f.get("url") or ""
                if not name or not dl:
                    continue
                low = name.lower()
                ext = low.rsplit(".", 1)[-1] if "." in low else ""
                if ext not in RAW_EXTS and ".raw" not in low:
                    continue
                if dl.startswith("/"):
                    dl = "https://www.iprox.cn" + dl
                out.append({"name": name, "url": dl,
                            "size": f.get("fileSize") or f.get("size") or None,
                            "repository": "iProX", "pxd": pxd,
                            "accession": str(dataset_id)})
    except Exception as e:
        print(f"    [iProX] API 解析失败: {e}")

    if not out:
        # 回退：XML 里的 FTP/HTTP 根直接遍历（如果有 file_uris）
        for u in px_info.get("file_uris") or []:
            nm = os.path.basename(urlparse(u).path)
            low = nm.lower()
            ext = low.rsplit(".", 1)[-1] if "." in low else ""
            if ext not in RAW_EXTS and ".raw" not in low:
                continue
            out.append({"name": nm, "url": u, "size": None,
                        "repository": "iProX", "pxd": pxd, "accession": pxd})
    return out


def resolve_panorama(pxd, px_info):
    """Panorama Public 主要是 Skyline 靶向项目，原始 raw 较少；若 XML 里有 ftp roots 就尝试列目录"""
    out = []
    for u in px_info.get("file_uris") or []:
        nm = os.path.basename(urlparse(u).path)
        low = nm.lower()
        ext = low.rsplit(".", 1)[-1] if "." in low else ""
        if ext not in RAW_EXTS and ".raw" not in low:
            continue
        out.append({"name": nm, "url": u, "size": None,
                    "repository": "PanoramaPublic", "pxd": pxd, "accession": pxd})
    return out


# ---------------- Main Orchestration ----------------

def resolve_files_for_pxd(pxd, repository, verbose=True):
    """综合解析一个 PXD 的所有候选 RAW/MS 文件 URL"""
    if verbose:
        print(f"[{pxd}] 解析 repository={repository}")
    files = []
    try:
        px_info = resolve_px_xml(pxd, hosting=repository)
        hosting = px_info.get("hosting") or repository
    except Exception as e:
        print(f"  PX XML 解析失败: {e}")
        px_info = {"hosting": repository, "ftp_roots": [], "file_uris": [], "repo_accession": None}
        hosting = repository

    # 1) PRIDE -> v3 API 最佳
    if hosting == "PRIDE":
        try:
            files = resolve_pride(pxd)
        except Exception as e:
            print(f"  PRIDE API 失败，回退到 PX XML 文件直链: {e}")
    # 2) jPOST -> storage HTTP 或 FTP 列目录
    if hosting == "jPOST" and not files:
        files = resolve_jpost(pxd, px_info)
    # 3) MassIVE -> TLS FTP 列目录
    if hosting == "MassIVE" and not files:
        files = resolve_massive(pxd, px_info)
    # 4) iProX -> iProX REST API
    if hosting == "iProX" and not files:
        files = resolve_iprox(pxd, px_info)
    # 5) Panorama
    if hosting in ("PanoramaPublic", "Panorama Public") and not files:
        files = resolve_panorama(pxd, px_info)

    # 通用兜底：PX XML 内的 file_uris 直接塞进来
    if not files and px_info.get("file_uris"):
        for u in px_info["file_uris"]:
            nm = os.path.basename(urlparse(u).path)
            low = nm.lower()
            ext = low.rsplit(".", 1)[-1] if "." in low else ""
            if ext not in RAW_EXTS and ".raw" not in low:
                continue
            files.append({"name": nm, "url": u, "size": None,
                          "repository": hosting, "pxd": pxd, "accession": pxd})

    if verbose:
        print(f"  解析到候选原始文件数: {len(files)}")
    return files


def _filename_collision_safe(dest_dir: Path, name: str, pxd: str, accession: str) -> Path:
    """避免同名文件覆盖：按 <pxd>__<原文件名> 形式重命名，必要时加序号"""
    safe_name = f"{pxd}__{name}"
    # 去掉 Windows 非法字符
    safe_name = re.sub(r'[<>:"/\\|?*]', "_", safe_name)
    target = dest_dir / safe_name
    if not target.exists():
        return target
    stem, ext = os.path.splitext(safe_name)
    i = 1
    while True:
        cand = dest_dir / f"{stem}_{i}{ext}"
        if not cand.exists():
            return cand
        i += 1


def _download_one(entry, out_dir: Path, manifest_by_url: dict,
                  chunk=DEFAULT_CHUNK, retries=3):
    """单个文件下载，支持断点续传（HTTP 206 或 ftplib REST）"""
    url = entry["url"]
    pxd = entry["pxd"]
    name = entry["name"]
    target = _filename_collision_safe(out_dir, name, pxd, entry.get("accession") or pxd)

    prior = manifest_by_url.get(url)
    if prior and prior.get("status") == "ok" and Path(prior["local_path"]).exists():
        return prior

    expected_size = entry.get("size")
    pr = urlparse(url)
    scheme = pr.scheme.lower()

    def _report(msg):
        print(f"  -> {target.name}: {msg}")

    for attempt in range(retries):
        try:
            existing = target.stat().st_size if target.exists() else 0
            if expected_size and existing >= int(expected_size) > 0:
                _report(f"已完整 (size={existing})")
                manifest_by_url[url] = {
                    **entry,
                    "local_path": str(target),
                    "status": "ok",
                    "sha256": None,
                    "error": "",
                    "downloaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                return manifest_by_url[url]

            if scheme in ("http", "https"):
                headers = {}
                if existing > 0:
                    headers["Range"] = f"bytes={existing}-"
                headers.setdefault("User-Agent", "px-downloader/1.0")
                with requests.get(url, stream=True, timeout=60, headers=headers) as r:
                    r.raise_for_status()
                    mode = "ab" if existing and r.status_code == 206 else "wb"
                    if mode == "wb":
                        existing = 0
                    with open(target, mode) as f:
                        for ck in r.iter_content(chunk_size=chunk):
                            if ck:
                                f.write(ck)
            elif scheme == "ftp":
                import ftplib
                host = pr.hostname
                path = pr.path
                user = "anonymous"
                passwd = "anon@example.com"
                # MassIVE/jPOST/iProX 各自动作
                try:
                    ftp = ftplib.FTP_TLS(host, timeout=60)
                    ftp.login(user, passwd)
                    try:
                        ftp.prot_p()
                    except Exception:
                        pass
                except Exception:
                    ftp = ftplib.FTP(host, timeout=60)
                    ftp.login(user, passwd)
                mode = "ab" if existing > 0 else "wb"
                if mode == "wb":
                    existing = 0
                try:
                    with open(target, mode) as f:
                        def cb(data, _f=f):
                            _f.write(data)
                        if existing > 0:
                            try:
                                ftp.retrbinary(f"RETR {path}", cb, rest=existing)
                            except Exception:
                                existing = 0
                                mode = "wb"
                                target.unlink(missing_ok=True)
                                with open(target, "wb") as f2:
                                    def cb2(data, _f2=f2): _f2.write(data)
                                    ftp.retrbinary(f"RETR {path}", cb2)
                        else:
                            ftp.retrbinary(f"RETR {path}", cb)
                finally:
                    try:
                        ftp.quit()
                    except Exception:
                        pass
            else:
                raise ValueError(f"不支持的 URL scheme: {scheme}")

            # 校验
            if expected_size:
                actual = target.stat().st_size
                if actual < int(expected_size):
                    raise RuntimeError(f"下载尺寸不足 {actual}/{expected_size}")
            sha = _sha256_of_file(target)
            manifest_by_url[url] = {
                **entry,
                "local_path": str(target),
                "status": "ok",
                "sha256": sha,
                "error": "",
                "downloaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            return manifest_by_url[url]
        except Exception as e:
            print(f"    下载失败 (attempt {attempt+1}/{retries}): {e}")
            if attempt + 1 < retries:
                time.sleep(1 + attempt)
            else:
                manifest_by_url[url] = {
                    **entry,
                    "local_path": str(target),
                    "status": "failed",
                    "sha256": None,
                    "error": str(e),
                    "downloaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
    return manifest_by_url[url]


# ---------------- Public API ----------------

def load_manifest(out_root: Path):
    out_root = Path(out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    m = {}
    mpath = out_root / "download_manifest.json"
    csv_path = out_root / "download_manifest.csv"
    if mpath.exists():
        with open(mpath, "r", encoding="utf-8") as f:
            m = json.load(f)
    return m, mpath, csv_path


def save_manifest(manifest_by_url, mpath: Path, csv_path: Path):
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest_by_url, f, ensure_ascii=False, indent=2)
    cols = ["pxd", "accession", "repository", "name", "status", "size",
            "local_path", "sha256", "error", "downloaded_at", "url"]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for url, row in manifest_by_url.items():
            r2 = {c: row.get(c, "") for c in cols}
            r2["url"] = url
            w.writerow(r2)


def build_download_queue(csv_path=DEFAULT_CSV, max_datasets=None,
                         repo_filter=None, max_files_per_dataset=None):
    """返回 [(pxd, repository, row_dict), ...]"""
    import pandas as pd
    df = pd.read_csv(csv_path, encoding="utf-8-sig")
    if repo_filter:
        df = df[df["repository"].isin(repo_filter)]
    queue = []
    for _, r in df.iterrows():
        pxd = r.get("dataset_identifier")
        repo = r.get("repository")
        if not pxd or not repo:
            continue
        queue.append((pxd, repo, r.to_dict()))
        if max_datasets and len(queue) >= max_datasets:
            break
    return queue


def run_download(csv_path=DEFAULT_CSV, out_dir=DEFAULT_OUT_DIR,
                 max_datasets=None, repo_filter=None,
                 max_files_total=None, max_files_per_dataset=20,
                 skip_resolved_ok=True, dry_run=False):
    out_dir = Path(out_dir)
    raw_out = out_dir / "raw"
    raw_out.mkdir(parents=True, exist_ok=True)

    manifest_by_url, mpath, csv_manifest_path = load_manifest(out_dir)
    queue = build_download_queue(csv_path=csv_path, max_datasets=max_datasets,
                                 repo_filter=repo_filter,
                                 max_files_per_dataset=max_files_per_dataset)
    print(f"[run_download] CSV 数据集队列: {len(queue)}")
    print(f"  输出目录: {out_dir}")
    print(f"  max_files_per_dataset={max_files_per_dataset}, max_files_total={max_files_total}, dry_run={dry_run}")

    # 解析阶段 (不下载)
    to_download = []
    for i, (pxd, repo, meta_row) in enumerate(queue):
        print(f"[{i+1}/{len(queue)}] {pxd} ({repo}) {meta_row.get('title','')[:70]}")
        try:
            files = resolve_files_for_pxd(pxd, repo)
        except Exception as e:
            print(f"  解析异常: {e}")
            continue
        n = 0
        for entry in files:
            url = entry["url"]
            if skip_resolved_ok and manifest_by_url.get(url, {}).get("status") == "ok":
                existing = Path(manifest_by_url[url]["local_path"])
                if existing.exists():
                    continue
            to_download.append(entry)
            n += 1
            if max_files_per_dataset and n >= max_files_per_dataset:
                break
            if max_files_total and len(to_download) >= max_files_total:
                break
        if max_files_total and len(to_download) >= max_files_total:
            break

    print(f"[run_download] 待下载文件总数: {len(to_download)}")
    if dry_run:
        print("[dry-run] 仅列出前20个：")
        for e in to_download[:20]:
            print(f"  {e['pxd']}  {e['repository']}  {e['name']}\n    {e['url']}")
        return None

    for idx, entry in enumerate(to_download):
        url = entry["url"]
        name = entry["name"]
        ok_before = manifest_by_url.get(url, {}).get("status") == "ok"
        if ok_before:
            continue
        print(f"[{idx+1}/{len(to_download)}] {entry['pxd']} | {entry['repository']} | {name}")
        _download_one(entry, raw_out, manifest_by_url)
        if (idx + 1) % 10 == 0:
            save_manifest(manifest_by_url, mpath, csv_manifest_path)
            print(f"  (checkpoint saved)")

    save_manifest(manifest_by_url, mpath, csv_manifest_path)
    ok = sum(1 for v in manifest_by_url.values() if v.get("status") == "ok")
    fail = sum(1 for v in manifest_by_url.values() if v.get("status") == "failed")
    print(f"[run_download] 完成。成功={ok}, 失败={fail}")
    print(f"  JSON: {mpath}")
    print(f"  CSV : {csv_manifest_path}")
    return manifest_by_url


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="下载 ProteomeXchange 公开数据集的原始质谱文件")
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="px_massspec_datasets.csv 路径")
    parser.add_argument("--out", default=str(DEFAULT_OUT_DIR), help=f"下载根目录 (默认 {DEFAULT_OUT_DIR})")
    parser.add_argument("--max-datasets", type=int, default=None, help="最多处理多少个 PXD 数据集")
    parser.add_argument("--max-files-per-dataset", type=int, default=50,
                        help="每个数据集最多下载多少个 RAW 文件 (默认 50，避免极端数据集)")
    parser.add_argument("--max-files-total", type=int, default=None,
                        help="全局最多下载多少个文件，None=无上限")
    parser.add_argument("--repo", default=None,
                        help="只处理指定仓库，逗号分隔: PRIDE,jPOST,MassIVE,iProX,PanoramaPublic")
    parser.add_argument("--dry-run", action="store_true",
                        help="只解析 URL 不下载，打印前20条预览")
    args = parser.parse_args()

    repo_filter = None
    if args.repo:
        repo_filter = [s.strip() for s in args.repo.split(",") if s.strip()]

    run_download(
        csv_path=Path(args.csv),
        out_dir=Path(args.out),
        max_datasets=args.max_datasets,
        repo_filter=repo_filter,
        max_files_total=args.max_files_total,
        max_files_per_dataset=args.max_files_per_dataset,
        dry_run=args.dry_run,
    )
