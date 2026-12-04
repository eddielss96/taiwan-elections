"""把中選會 votedata.zip 解壓後的 CSV 匯入 SQLite（階段 1）。

用法：python pipeline/ingest.py
輸入：data/raw/extracted/votedata/votedata/**
輸出：data/db/elections.sqlite、data/db/ingest_report.md
"""
import csv
import io
import os
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "raw" / "extracted" / "votedata" / "votedata"
DB = ROOT / "data" / "db" / "elections.sqlite"
REPORT = ROOT / "data" / "db" / "ingest_report.md"

# --------------------------------------------------------------------------
# 選舉單位分類：相對路徑 -> (日期, 類別)。日期為依公開資訊填入，date_assumed=1 者待核對。
# --------------------------------------------------------------------------
SKIP_RULES = [
    (r"^voteData/1994", "1996 年以前"),
    (r"^voteData/3屆立委", "1995 年選舉，在 1996 年以前"),
    (r"立委補選|補選|重行選舉", "補選與重選，列入後續階段"),
    (r"^2018_2021公投", "公投，不屬選舉，列入後續階段"),
    (r"/old/", "2016 old/ 與新版內容相同"),
    (r"2008 12任總統", "與 20080322-總統 重複"),
]

DATES = [  # (路徑關鍵字, 日期)；依序比對，先符合者生效
    (r"1996國大|9任總統", "1996-03-23"),
    (r"1997縣市長", "1997-11-29"),
    (r"1998|4屆立委", "1998-12-05"),
    (r"2000年10任總統", "2000-03-18"),
    (r"2001縣市長|5屆立委", "2001-12-01"),
    (r"^voteData/2002", "2002-12-07"),
    (r"2004\s+11任總統", "2004-03-20"),
    (r"2004第6屆立法委員", "2004-12-11"),
    (r"2005任務型國代", "2005-05-14"),
    (r"^voteData/2005", "2005-12-03"),
    (r"^voteData/2006", "2006-12-09"),
    (r"2008立委", "2008-01-12"),
    (r"20080322-總統", "2008-03-22"),
    (r"^voteData/2009|20091205", "2009-12-05"),
    (r"^voteData/2010", "2010-11-27"),
    (r"^voteData/2012|20120114", "2012-01-14"),
    (r"^voteData/2014", "2014-11-29"),
    (r"^voteData/2016", "2016-01-16"),
    (r"^voteData/2018", "2018-11-24"),
    (r"^voteData/2020", "2020-01-11"),
    (r"^voteData/2022", "2022-11-26"),
    (r"^voteData/2024", "2024-01-13"),
]

CODE_2022 = {
    "C1": "mayor", "D1": "township_mayor", "D2": "district_chief_ab",
    "R1": "township_rep_district", "R2": "township_rep_plain", "R3": "district_rep_ab",
    "T1": "council_district", "T2": "council_plain", "T3": "council_mountain",
    "V1": "village_chief",
}


def classify(rel):
    """回傳 (category, date) 或 None。"""
    p = rel.replace("\\", "/")
    # 「總統立委」「總統及立委」是上層資料夾，不能用來判斷子資料夾的類別
    p_cls = re.sub(r"總統及立委|總統立委", "", p)
    date = next((d for pat, d in DATES if re.search(pat, p)), None)
    parts = p.split("/")
    muni = bool(re.search(r"直轄市|五都|1994|^voteData/1998.*直轄", p_cls))
    if "2022-111" in p_cls:
        code = parts[2] if len(parts) > 2 else ""
        cat = CODE_2022.get(code)
        if cat in ("mayor", "council_district", "council_plain", "council_mountain"):
            scope = "municipal" if parts[-1] == "prv" else "county"
            cat = f"{scope}_{cat}"
        return cat, date
    if "不分區" in p:
        return "legislator_party_list", date
    if "總統" in p_cls:
        return "president", date
    if "立委" in p_cls or "立法委員" in p_cls:
        if "不分區" in p_cls:
            return "legislator_party_list", date
        if "山地" in p_cls or "山原" in p_cls:
            return "legislator_mountain", date
        if "平地" in p_cls or "平原" in p_cls:
            return "legislator_plain", date
        return "legislator_district", date
    if "國代" in p_cls or "國大" in p_cls:
        suffix = "task" if "任務型" in p_cls else "ordinary"
        return f"national_assembly_{suffix}", date
    scope = "municipal" if muni else "county"
    if re.search(r"村里長|里長", p_cls):
        return "village_chief", date
    if re.search(r"區長", p_cls):
        return "district_chief_ab", date
    if re.search(r"區民代表", p_cls):
        return "district_rep_ab", date
    if re.search(r"鄉鎮市長|鄉鎮長", p_cls):
        return "township_mayor", date
    if re.search(r"鄉鎮市民.*平原", p_cls):
        return "township_rep_plain", date
    if re.search(r"鄉鎮市民代表", p_cls):
        return "township_rep_district", date
    if re.search(r"議員", p_cls):
        if "山地" in p_cls or "山原" in p_cls:
            return f"{scope}_council_mountain", date
        if "平地" in p_cls or "平原" in p_cls or "原住民" in p_cls:
            return f"{scope}_council_plain", date
        return f"{scope}_council_district", date
    if re.search(r"縣市長|市長", p_cls):
        # 2009 的「縣市長」是縣市；2010、2014 的「市長」位於五都/直轄市資料夾
        if re.search(r"縣市長|縣市市長", p_cls) and "直轄市" not in p_cls:
            return "county_mayor", date
        return "municipal_mayor", date
    return None, date


# --------------------------------------------------------------------------
# 讀檔
# --------------------------------------------------------------------------
def read_text(path):
    b = path.read_bytes()
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return b.decode("cp950", "replace")


def clean(v):
    return v.strip().lstrip("'").strip()


def rows(path):
    for r in csv.reader(io.StringIO(read_text(path))):
        if r:
            yield [clean(x) for x in r]


def find_files(d, base):
    """base: elbase 等。優先 base.csv，其次 base_*.csv。"""
    p = d / f"{base}.csv"
    if p.exists():
        return [p]
    return sorted(d.glob(f"{base}_*.csv"))


def to_int(v, default=None):
    try:
        return int(float(v.replace(",", "")))
    except (ValueError, AttributeError):
        return default


def to_float(v):
    try:
        return float(v)
    except (ValueError, AttributeError):
        return None


def roc_birth(v):
    """'0480806' -> ('1959-08-06', 1959)；只有年的回傳 (None, 年)。"""
    v = v.strip()
    if not v.isdigit() or int(v) == 0:
        return None, None
    v = v.zfill(7)
    y, m, d = int(v[:3]) + 1911, int(v[3:5]), int(v[5:7])
    if m == 0 or d == 0:
        return None, y
    return f"{y:04d}-{m:02d}-{d:02d}", y


ZERO = ("00", "000", "00", "000", "0000")


def build_scope_index(scopes):
    """scopes: cand_no -> [scope tuple]。回傳 (字典 key->原範圍字串, 由細到粗的遮罩列表)。

    早期資料的候選人範圍常把「選區」填成佔位值（如 01），但得票列的選區為 00；
    因此除了原始範圍外，另外建立「選區歸零」的備用鍵（原始鍵優先）。
    """
    exact, fallback, masks = {}, {}, set()
    for no, lst in scopes.items():
        for sc in lst:
            sstr = "|".join(sc)
            exact[(no,) + sc] = sstr
            masks.add(tuple(v != z for v, z in zip(sc, ZERO)))
            if sc[2] != ZERO[2]:
                alt = sc[:2] + (ZERO[2],) + sc[3:]
                fallback.setdefault((no,) + alt, sstr)
                masks.add(tuple(v != z for v, z in zip(alt, ZERO)))
    return exact, fallback, sorted(masks, key=lambda m: -sum(m))


def match_scope(index, cand_no, row):
    """找出該得票列所屬的候選人範圍；找不到回傳 None（跨範圍的彙總列）。"""
    exact, fallback, masks = index
    for table in (exact, fallback):
        for m in masks:
            key = (cand_no,) + tuple(v if keep else z for v, keep, z in zip(row, m, ZERO))
            if key in table:
                return table[key]
    return None


def level_of(town, village, station):
    if station not in ("", "0") and not set(station) <= {"0"}:
        return "station"
    if village != "0000":
        return "village"
    if town != "000":
        return "town"
    return "region"


SCHEMA = """
DROP TABLE IF EXISTS contest; DROP TABLE IF EXISTS party; DROP TABLE IF EXISTS area;
DROP TABLE IF EXISTS candidate; DROP TABLE IF EXISTS turnout; DROP TABLE IF EXISTS vote;
DROP TABLE IF EXISTS nominee; DROP TABLE IF EXISTS skipped;
CREATE TABLE contest(contest_id TEXT PRIMARY KEY, rel_path TEXT, category TEXT, election_date TEXT,
  year INTEGER, date_assumed INTEGER DEFAULT 1, note TEXT);
CREATE TABLE party(contest_id TEXT, party_code TEXT, party_name TEXT);
CREATE TABLE area(contest_id TEXT, prv TEXT, city TEXT, dept TEXT, town TEXT, village TEXT, name TEXT);
CREATE TABLE candidate(contest_id TEXT, prv TEXT, city TEXT, dept TEXT, town TEXT, village TEXT, cand_no TEXT, name TEXT,
  party_code TEXT, sex TEXT, birth_date TEXT, birth_year INTEGER, age INTEGER, birthplace TEXT,
  education TEXT, incumbent TEXT, elected TEXT, vice TEXT);
CREATE TABLE turnout(contest_id TEXT, prv TEXT, city TEXT, dept TEXT, town TEXT, village TEXT, station TEXT,
  level TEXT, valid_votes INTEGER, invalid_votes INTEGER, cast_votes INTEGER, electors INTEGER,
  population INTEGER, turnout_pct REAL, x11 TEXT, x12 TEXT, x13 TEXT, x14 TEXT, x15 TEXT, x16 TEXT,
  x17 TEXT, x19 TEXT);
CREATE TABLE vote(contest_id TEXT, prv TEXT, city TEXT, dept TEXT, town TEXT, village TEXT, station TEXT,
  level TEXT, cand_no TEXT, votes INTEGER, pct REAL, elected TEXT, cand_scope TEXT);
CREATE TABLE nominee(contest_id TEXT, party_no TEXT, rank TEXT, name TEXT, sex TEXT, birth_date TEXT,
  birth_year INTEGER, age INTEGER, birthplace TEXT, education TEXT, incumbent TEXT, elected TEXT);
CREATE TABLE skipped(rel_path TEXT, reason TEXT);
"""


def main():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    report = []
    warn = []
    base = SRC
    units = []
    for d, _, files in os.walk(base):
        if any(f.startswith("elctks") and f.endswith(".csv") for f in files):
            units.append(Path(d))
    units.sort()
    done = 0
    for d in units:
        rel = d.relative_to(base).as_posix()
        reason = next((why for pat, why in SKIP_RULES if re.search(pat, rel)), None)
        if reason:
            con.execute("INSERT INTO skipped VALUES(?,?)", (rel, reason))
            continue
        cat, date = classify(rel)
        if not cat or not date:
            con.execute("INSERT INTO skipped VALUES(?,?)", (rel, f"無法分類 cat={cat} date={date}"))
            warn.append(f"無法分類：{rel}")
            continue
        cid = re.sub(r"\s+", "", rel.replace("voteData/", "")).replace("/", "|")
        con.execute("INSERT INTO contest(contest_id,rel_path,category,election_date,year) VALUES(?,?,?,?,?)",
                    (cid, rel, cat, date, int(date[:4])))

        for f in find_files(d, "elpaty"):
            con.executemany("INSERT INTO party VALUES(?,?,?)",
                            [(cid, r[0], r[1]) for r in rows(f) if len(r) >= 2])
        for f in find_files(d, "elbase"):
            con.executemany("INSERT INTO area VALUES(?,?,?,?,?,?,?)",
                            [(cid, *r[:6]) for r in rows(f) if len(r) >= 6])
        scopes = {}
        for f in find_files(d, "elcand"):
            out = []
            for r in rows(f):
                if len(r) != 16:
                    warn.append(f"{rel}/{f.name} elcand 欄位數 {len(r)}")
                    continue
                bd, by = roc_birth(r[9])
                out.append((cid, r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], bd, by, to_int(r[10]),
                            r[11], r[12], r[13], r[14], r[15]))
                scopes.setdefault(r[5], []).append(tuple(r[:5]))
            con.executemany("INSERT INTO candidate VALUES(" + ",".join("?" * 18) + ")", out)
        for f in find_files(d, "elprof"):
            out = []
            for r in rows(f):
                if len(r) != 20:
                    warn.append(f"{rel}/{f.name} elprof 欄位數 {len(r)}")
                    continue
                lv = level_of(r[3], r[4], r[5])
                out.append((cid, r[0], r[1], r[2], r[3], r[4], r[5], lv, to_int(r[6]), to_int(r[7]),
                            to_int(r[8]), to_int(r[9]), to_int(r[10]), to_float(r[18]),
                            r[11], r[12], r[13], r[14], r[15], r[16], r[17], r[19]))
            con.executemany("INSERT INTO turnout VALUES(" + ",".join("?" * 22) + ")", out)
        sidx = build_scope_index(scopes)
        for f in find_files(d, "elctks"):
            out = []
            for r in rows(f):
                if len(r) != 10:
                    warn.append(f"{rel}/{f.name} elctks 欄位數 {len(r)}")
                    continue
                lv = level_of(r[3], r[4], r[5])
                out.append((cid, r[0], r[1], r[2], r[3], r[4], r[5], lv, r[6], to_int(r[7]),
                            to_float(r[8]), r[9], match_scope(sidx, r[6], r[:5])))
            con.executemany("INSERT INTO vote VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", out)
        for f in find_files(d, "elrepm"):
            out = []
            for r in rows(f):
                if len(r) != 10:
                    continue
                bd, by = roc_birth(r[4])
                out.append((cid, r[0], r[1], r[2], r[3], bd, by, to_int(r[5]), r[6], r[7], r[8], r[9]))
            con.executemany("INSERT INTO nominee VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", out)
        done += 1
    con.execute("CREATE INDEX ix_vote ON vote(contest_id, level, cand_no)")
    con.execute("CREATE INDEX ix_turnout ON turnout(contest_id, level)")
    con.commit()

    # ---- 驗證 ----
    checks = []
    for cid, cat, date in con.execute("SELECT contest_id, category, election_date FROM contest ORDER BY election_date, contest_id").fetchall():
        sv = con.execute("SELECT COALESCE(SUM(votes),0), COUNT(*) FROM vote WHERE contest_id=? AND level='station'", (cid,)).fetchone()
        st = con.execute("SELECT COALESCE(SUM(valid_votes),0), COUNT(*), COALESCE(SUM(cast_votes),0), COALESCE(SUM(electors),0) FROM turnout WHERE contest_id=? AND level='station'", (cid,)).fetchone()
        rv = con.execute("SELECT COALESCE(SUM(votes),0) FROM vote WHERE contest_id=? AND level!='station'", (cid,)).fetchone()[0]
        checks.append((cid, cat, date, sv[1], sv[0], st[1], st[0], st[2], st[3], rv))
    bad = [c for c in checks if c[3] > 0 and c[4] != c[6]]
    nostation = [c for c in checks if c[3] == 0]
    skipped = con.execute("SELECT rel_path, reason FROM skipped").fetchall()
    lines = ["# 階段 1 匯入報告", ""]
    lines += [f"- 匯入選舉單位：{done}；略過：{len(skipped)}；警告：{len(warn)}",
              f"- 得票加總 ≠ 有效票（投開票所層級）：{len(bad)} 個",
              f"- 沒有投開票所層級資料（只有彙總列）：{len(nostation)} 個", ""]
    lines += ["## 驗證明細（投開票所層級）", "",
              "| 單位 | 類別 | 日期 | 得票列(所) | 得票總和 | 概況列(所) | 有效票總和 | 投票數 | 選舉人 | 結果 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for c in checks:
        ok = "OK" if (c[3] > 0 and c[4] == c[6]) else ("僅彙總列" if c[3] == 0 else "不符")
        lines.append(f"| {c[0]} | {c[1]} | {c[2]} | {c[3]} | {c[4]:,} | {c[5]} | {c[6]:,} | {c[7]:,} | {c[8]:,} | {ok} |")
    lines += ["", "## 略過", ""] + [f"- {p}：{w}" for p, w in skipped]
    lines += ["", "## 警告", ""] + [f"- {w}" for w in warn[:200]]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"imported={done} skipped={len(skipped)} warn={len(warn)} bad={len(bad)} nostation={len(nostation)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
