"""從中選會選舉資料庫的公開 JSON 抓取指定年份的選舉原始資料。

用法：
  python pipeline/fetch_cec.py --year 2026 --list     只列出清單
  python pipeline/fetch_cec.py --year 2026            抓取並存到 data/raw/cec/
資料路徑格式（由網站前端程式碼得知，非官方公告介面，日後可能變動）：
  /static/elections/list/ELC_{subject}.json
  /static/elections/data/{areas|tickets|profiles}/ELC/{subject}/{legis}/{theme}/{level}/{key}.json
  level：N 全國、C 縣市、D 區鄉鎮、L 村里、T 投開票所
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://db.cec.gov.tw"
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "cec"
DELAY = 0.25
UA = "election-stats-research/0.1"


def get(path, tries=3):
    """回傳 (狀態碼, bytes)；404 不重試。"""
    url = BASE + path
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 404, b""
            err = e.code
        except Exception as e:  # 網路錯誤
            err = repr(e)
        time.sleep(1.5 * (i + 1))
    return err, b""


def save(path, body):
    p = RAW / path.lstrip("/")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)


def fetch_cached(path, log):
    p = RAW / path.lstrip("/")
    if p.exists() and p.stat().st_size > 0:
        return json.loads(p.read_bytes())
    time.sleep(DELAY)
    st, body = get(path)
    if st == 200:
        save(path, body)
        return json.loads(body)
    log.append((path, st))
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", required=True)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    log = []
    subjects = fetch_cached("/static/elections/configs/ELC_subjects.json", log)
    themes = []
    for s in subjects:
        lst = fetch_cached(f"/static/elections/list/ELC_{s['subject_id']}.json", log)
        for grp in lst or []:
            for t in grp["theme_items"]:
                if str(t["vote_date"]).startswith(a.year) and t["has_data"]:
                    themes.append(t)
    seen = set()
    uniq = []
    for t in themes:
        k = (t["subject_id"], t["legislator_type_id"], t["theme_id"], t["prv_code"], t["city_code"])
        if k not in seen:
            seen.add(k)
            uniq.append(t)
    for t in uniq:
        print(t["subject_id"], t["legislator_type_id"], t["theme_name"], t["vote_date"], t["data_level"],
              f'{t["prv_code"]}_{t["city_code"]}_{t["area_code"]}_{t["dept_code"]}_{t["li_code"]}',
              t["data_tckt_seq"])
    print(len(uniq), "themes")
    if a.list:
        return

    for t in uniq:
        sub, leg, th = t["subject_id"], t["legislator_type_id"], t["theme_id"]
        top = f'{t["prv_code"]}_{t["city_code"]}_{t["area_code"]}_{t["dept_code"]}_{t["li_code"]}'
        pre = f"/static/elections/data/%s/ELC/{sub}/{leg}/{th}"
        seqs = {"tickets": t["data_tckt_seq"], "profiles": t["data_prof_seq"],
                "areas": sorted(set(t["data_tckt_seq"]) | set(t["data_prof_seq"]) | {"N", "C"})}
        areas = fetch_cached(f"{pre % 'areas'}/C/{top}.json", log) or {}
        keys = []
        for rows in areas.values():
            for r in rows:
                keys.append("_".join([r["prv_code"], r["city_code"], r["area_code"], r["dept_code"], r["li_code"]]))
        print(t["theme_name"], t["legislator_type_id"], "子區域", len(keys), flush=True)
        for kind, levels in seqs.items():
            for lv in levels:
                for key in [top] + keys:
                    fetch_cached(f"{pre % kind}/{lv}/{key}.json", log)
    (RAW / f"fetch_log_{a.year}.txt").write_text("\n".join(f"{s}\t{p}" for p, s in log), encoding="utf-8")
    print("無資料或失敗：", len(log))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
