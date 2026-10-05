# -*- coding: utf-8 -*-
"""
ProteomeXchange 质谱（蛋白质组学）数据集批量爬取脚本

数据源：ProteomeXchange PROXI API
  https://proteomecentral.proteomexchange.org/api/proxi/v0.1/datasets

说明：
- ProteomeXchange 是全球蛋白质组学（质谱）数据的统一仓库，收录 PRIDE / MassIVE /
  jPOST / iProX 等仓库的全部质谱数据集，全库约 5.6 万条，均为质谱数据。
- 通过分页接口抓取数据集元信息，达到 TARGET_COUNT 后停止，结果落盘为 JSON。
- 断点续爬：以 dataset_identifier 去重，中断后重跑会跳过已爬取记录；
  若存在旧版 CSV 成果（information/px_massspec_datasets.csv），首次运行自动迁移。
"""

import csv
import json
import os
import random
import re
import time
from pathlib import Path

import requests

# ============================ 运行配置 ============================
TARGET_COUNT = 50000          # 目标抓取条数（PX 全库约 56884，可满足）
PAGE_SIZE = 2000              # 每页条数（服务端实测最大支持 5000，2000 较稳）
MAX_RETRIES = 5               # 单页最大重试次数
REQUEST_TIMEOUT = 60          # 单次请求超时（秒）
SLEEP_MIN, SLEEP_MAX = 0.3, 1.0   # 每页间隔随机延迟（秒）
RESUME = True                 # 是否断点续爬

API_URL = "https://proteomecentral.proteomexchange.org/api/proxi/v0.1/datasets"

# 路径以仓库根目录（本脚本的上级目录）为基准，保证任意 cwd 下运行一致
BASE_DIR = Path(__file__).resolve().parent.parent
INFO_DIR = BASE_DIR / "information"
OUTPUT_JSON = INFO_DIR / "px_massspec_datasets.json"
LEGACY_CSV = INFO_DIR / "px_massspec_datasets.csv"

# 服务端 result_set.datasets_title_list 对应的字段顺序
FIELD_TITLES = [
    "dataset_identifier",   # 数据集编号（PXD/MSV/等）
    "title",                # 标题
    "repository",           # 来源仓库（PRIDE/MassIVE/jPOST/iProX/...）
    "species",              # 物种
    "sdrf",                 # SDRF 状态
    "files_raw_total",      # 原始文件数/总文件数
    "instrument",           # 质谱仪型号
    "publications",         # 发表信息（含 HTML 链接）
    "lab_head",             # 实验室负责人
    "announce_date",        # 公布日期
    "keywords",             # 关键词
]
# 输出时额外派生的字段
EXTRA_FIELDS = ["publication_dois", "raw_files", "total_files"]
ALL_FIELDS = FIELD_TITLES + EXTRA_FIELDS


def fetch_page(page_number, page_size=PAGE_SIZE, session=None):
    """抓取一页数据集，返回 (datasets_list, result_set_dict)。"""
    s = session or requests
    params = {"pageSize": page_size, "pageNumber": page_number}
    headers = {"User-Agent": "Mozilla/5.0 (PX dataset crawler)"}
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = s.get(API_URL, params=params, timeout=REQUEST_TIMEOUT, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            status = data.get("status", {})
            if status.get("status_code") and status["status_code"] >= 400:
                raise RuntimeError(f"API 返回错误状态: {status}")
            return data.get("datasets", []), data.get("result_set", {})
        except Exception as e:
            last_err = e
            wait = min(2 ** attempt, 30) + random.random()
            print(f"  [page {page_number}] 第 {attempt} 次请求失败: {e} "
                  f"→ {wait:.1f}s 后重试")
            time.sleep(wait)
    raise RuntimeError(f"page {page_number} 重试 {MAX_RETRIES} 次仍失败: {last_err}")


def parse_row(row):
    """
    服务端返回的每条数据是一个按 FIELD_TITLES 顺序排列的 list。
    解析为有序字段 dict，并对 publications / files 做派生字段处理。
    """
    rec = {}
    for k, v in zip(FIELD_TITLES, row):
        rec[k] = "" if v is None else str(v).strip()

    # 从 publications 的 HTML 中提取 DOI
    pubs = rec.get("publications", "")
    dois = re.findall(r"10\.\d{4,9}/[^\s<>\"'\\]+", pubs)
    rec["publication_dois"] = "; ".join(dict.fromkeys(dois))  # 去重保序

    # files_raw_total 形如 "1/4"
    ft = rec.get("files_raw_total", "")
    m = re.match(r"(\d+)\s*/\s*(\d+)", ft)
    if m:
        rec["raw_files"], rec["total_files"] = m.group(1), m.group(2)
    else:
        rec["raw_files"], rec["total_files"] = "", ""

    # 按统一字段顺序输出
    return {k: rec.get(k, "") for k in ALL_FIELDS}


def migrate_csv(csv_path):
    """将旧版 CSV 成果迁移为记录列表。"""
    records = []
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            records.append({k: (row.get(k) or "") for k in ALL_FIELDS})
    print(f"已从旧版 CSV 迁移 {len(records)} 条: {csv_path}")
    return records


def load_records(json_path):
    """读取已有 JSON 记录。"""
    with open(json_path, "r", encoding="utf-8") as f:
        records = json.load(f)
    if not isinstance(records, list):
        raise ValueError(f"JSON 格式不是记录列表: {json_path}")
    return records


def save_json_atomic(records, json_path):
    """先写临时文件再原子替换，避免中断导致成果损坏。"""
    json_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = json_path.with_suffix(json_path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, json_path)


def main():
    print(f"目标: {TARGET_COUNT} 条质谱数据集")
    print(f"输出: {OUTPUT_JSON}\n")

    # ---------- 载入已有成果（JSON → 旧版 CSV 迁移 → 全新开始） ----------
    records = []
    if RESUME and OUTPUT_JSON.exists() and OUTPUT_JSON.stat().st_size > 0:
        records = load_records(OUTPUT_JSON)
        print(f"已有 JSON 记录: {len(records)} 条")
    elif RESUME and LEGACY_CSV.exists() and LEGACY_CSV.stat().st_size > 0:
        records = migrate_csv(LEGACY_CSV)
    else:
        print("未发现已有成果，全新开始爬取")

    existing_ids = {r.get("dataset_identifier", "") for r in records}
    existing_ids.discard("")
    print(f"去重编号数: {len(existing_ids)}\n")

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (PX dataset crawler)"})

    collected = len(existing_ids)
    page = 1
    try:
        while collected < TARGET_COUNT:
            datasets, rs = fetch_page(page, session=session)
            if not datasets:
                print(f"第 {page} 页返回空，抓取结束")
                break

            new_in_page = 0
            for row in datasets:
                if not isinstance(row, list):
                    continue
                rec = parse_row(row)
                did = rec["dataset_identifier"]
                if not did or did in existing_ids:
                    continue
                existing_ids.add(did)
                records.append(rec)
                collected += 1
                new_in_page += 1
                if collected >= TARGET_COUNT:
                    break

            save_json_atomic(records, OUTPUT_JSON)
            print(f"第 {page} 页: 本页新增 {new_in_page} 条，累计 {collected} 条（已保存）")

            if collected >= TARGET_COUNT:
                break
            # 本页返回条数不足页大小 → 已到末尾
            if rs.get("n_rows_returned", PAGE_SIZE) < PAGE_SIZE:
                print("已到达数据集末尾，无更多数据")
                break
            page += 1
            time.sleep(random.uniform(SLEEP_MIN, SLEEP_MAX))
    except KeyboardInterrupt:
        print("\n用户中断，已保存当前进度，可重跑续爬")
    except Exception as e:
        print(f"\n抓取异常终止: {e}（进度已保存至最后一次成功分页）")

    # 最终保存与校验（覆盖“CSV 迁移后未爬取”的情况）
    save_json_atomic(records, OUTPUT_JSON)
    final_ids = {r.get("dataset_identifier", "") for r in records}
    final_ids.discard("")
    size_kb = OUTPUT_JSON.stat().st_size / 1024
    print("\n==================== 完成 ====================")
    print(f"输出文件 : {OUTPUT_JSON.resolve()}")
    print(f"记录条数 : {len(records)}")
    print(f"唯一编号 : {len(final_ids)}")
    print(f"文件大小 : {size_kb:.1f} KB")
    print(f"是否达标 : {'是' if len(records) >= TARGET_COUNT else '否（不足，请重跑续爬）'}")


if __name__ == "__main__":
    main()
