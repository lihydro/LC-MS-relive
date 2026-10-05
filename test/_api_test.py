import requests
from urllib.request import urlopen, Request
import json

def test_pride_api(pxd="PXD040482"):
    print(f"=== PRIDE API v3: files list of {pxd} ===")
    url = f"https://www.ebi.ac.uk/pride/ws/archive/v3/projects/{pxd}/files?pageSize=50&page=0"
    try:
        r = requests.get(url, timeout=30, headers={"Accept": "application/json"})
        print(f"  HTTP {r.status_code}")
        j = r.json()
        items = None
        # PRIDE v3 返回顶层可能是 list (项目file条目) 或 dict with _embedded/files
        if isinstance(j, list):
            items = j
        elif isinstance(j, dict):
            if "files" in j:
                items = j["files"]
            elif "_embedded" in j and isinstance(j["_embedded"], dict):
                if "files" in j["_embedded"]:
                    items = j["_embedded"]["files"]
                else:
                    items = list(j["_embedded"].values())[0]
            elif "page" in j:
                items = j["page"]
        if isinstance(items, list):
            print(f"  文件列表条目数: {len(items)}")
            exts = {}
            raw_count = 0
            for it in items[:500]:
                if not isinstance(it, dict):
                    continue
                nm = (it.get("fileName") or it.get("name") or "").lower()
                ext = nm.rsplit(".",1)[-1] if "." in nm else nm
                exts[ext] = exts.get(ext, 0) + 1
                if ext in ("raw","mzml","wiff","d","t2d","mgf","raw_old") or ".raw" in nm:
                    raw_count += 1
            print(f"  扩展名分布 (前500条抽样): {sorted(exts.items(), key=lambda x: -x[1])[:15]}")
            print(f"  看起来像原始谱图数据的文件 (raw/wiff/mzml/d): {raw_count}")
            for it in items:
                links = (it.get("_links") or {}) if isinstance(it, dict) else {}
                dl = None
                if isinstance(links, dict):
                    dl_link = links.get("download")
                    if isinstance(dl_link, dict):
                        dl = dl_link.get("href")
                    elif isinstance(dl_link, str):
                        dl = dl_link
                if dl:
                    print(f"  示例 download URL: {dl}")
                    break
                if isinstance(it, dict):
                    uri = it.get("publicFileDownloadLink")
                    if uri:
                        print(f"  示例 publicFileDownloadLink: {uri}")
                        break
        else:
            top_type = type(j).__name__
            hint = list(j.keys())[:20] if isinstance(j, dict) else f"len={len(j)}"
            print(f"  无法解析文件列表, top={top_type}, 提示: {hint}")
    except Exception as e:
        import traceback; traceback.print_exc()
        print(f"  ❌ 失败: {e}")


def test_px_ftp_xml(pxd="PXD040482"):
    print(f"\n=== ProteomeXchange GetDataset XML: {pxd} ===")
    url = f"https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID={pxd}&outputMode=XML&test=no"
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=30) as r:
            data = r.read(12000).decode("utf-8", errors="ignore")
        print(f"  HTTP OK, 读取前 {len(data)} 字符")
        import re
        ftps = re.findall(r'value="(ftp[^"]+)"', data)
        ftps_clean = []
        for u in ftps:
            if u not in ftps_clean:
                ftps_clean.append(u)
        print(f"  FTP locations (去重): {ftps_clean}")
        hosting = re.findall(r'hostingRepository="([^"]+)"', data)
        print(f"  HostingRepository: {hosting}")
        # 直接拿完整 file URI
        file_uris = re.findall(r'value="(ftp[^"]+)"', data)
        raw_uris = [u for u in file_uris if re.search(r"\.(raw|Raw|RAW|mzML|mzml|wiff|WIFF|d|mgf|MGF|zip)$", u)]
        print(f"  文件URI中疑似原始谱图/结果文件的数: {len(raw_uris)}  (前5: {raw_uris[:5]})")
    except Exception as e:
        import traceback; traceback.print_exc()
        print(f"  ❌ 失败: {e}")


def test_jpost_files(pxd="PXD084161"):
    """jPOST -> ProteomeXchange XML 查 repository accession (JPST...) 再走 FTP"""
    print(f"\n=== jPOST via PX XML + FTP: {pxd} ===")
    url = f"https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID={pxd}&outputMode=XML&test=no"
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=30) as r:
            data = r.read(12000).decode("utf-8", errors="ignore")
        import re
        hosting = re.findall(r'hostingRepository="([^"]+)"', data)
        ftps = re.findall(r'value="(ftp://ftp\.jpostdb\.org[^"]+)"', data)
        print(f"  hostingRepository={hosting}")
        print(f"  jPOST FTPs: {list(dict.fromkeys(ftps))[:5]}")
        # 另一个直接 HTTP 直链的方式 storage.jpostdb.org
        # 提取 accession: JPSTxxxxxx (从URI/FTPLink中)
        jpst = re.findall(r'(JPST\d{6})', data)
        jpst = list(dict.fromkeys(jpst))
        print(f"  识别到 JPST accessions: {jpst[:5]}")
        if jpst:
            test_url = f"https://storage.jpostdb.org/{jpst[0]}/"
            print(f"  尝试 storage HTTP index: {test_url} (由 jPOST NAR 2025 文档验证该格式存在)")
    except Exception as e:
        import traceback; traceback.print_exc()
        print(f"  ❌ 失败: {e}")


def test_massive_ftp_listing():
    """用 PX XML 拿 MSV id + FTP 路径，再 ftplib 走 Explicit TLS (FTP over TLS)"""
    pxd = "PXD084161"   # MassIVE 示例
    print(f"\n=== MassIVE via PX XML + explicit TLS FTP: {pxd} ===")
    import re
    url = f"https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID={pxd}&outputMode=XML&test=no"
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=30) as r:
            data = r.read(12000).decode("utf-8", errors="ignore")
        hosting = re.findall(r'hostingRepository="([^"]+)"', data)
        all_ftp = re.findall(r'value="(ftp://[^"]+)"', data)
        all_ftp = list(dict.fromkeys(all_ftp))
        print(f"  hostingRepository={hosting}")
        print(f"  PX 暴露 FTPs = {all_ftp[:5]}")
    except Exception as e:
        print(f"  PX XML 失败: {e}")

    # MassIVE 现在要求 TLS -> FTP_TLS
    import ftplib
    try:
        ftp = ftplib.FTP_TLS("massive.ucsd.edu", timeout=20)
        ftp.login("anonymous", "anon@example.com")
        try:
            ftp.cwd("/v01/MSV000081382")
        except Exception:
            ftp.cwd("/MSV000081382")
        nlst = ftp.nlst()[:20]
        print(f"  TLS FTP massive.ucsd.edu CD 成功, 前20条: {nlst}")
        ftp.quit()
    except Exception as e:
        print(f"  TLS massive.ucsd.edu 失败: {e}")
        # 再试 massive-ftp
        try:
            ftp = ftplib.FTP_TLS("massive-ftp.ucsd.edu", timeout=20)
            ftp.login("anonymous", "anon@example.com")
            try:
                ftp.cwd("/v01/MSV000081382")
            except Exception:
                try:
                    ftp.cwd("/MSV000081382")
                except Exception:
                    nlst = ftp.nlst()[:15]
                    print(f"  根目录: {nlst}")
                    return
            nlst = ftp.nlst()[:20]
            print(f"  TLS massive-ftp.ucsd.edu CD OK, 前20: {nlst}")
            ftp.quit()
        except Exception as e2:
            print(f"  TLS massive-ftp.ucsd.edu 也失败: {e2}")


if __name__ == "__main__":
    test_pride_api("PXD040482")
    test_px_ftp_xml("PXD040482")
    test_px_ftp_xml("PXD069591")
    test_jpost_files("PXD069128")  # 原 CSV repository=jPOST
    test_massive_ftp_listing()
