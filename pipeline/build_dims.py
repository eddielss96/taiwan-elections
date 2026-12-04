"""建立跨屆對照維度表：政黨、縣市。重跑會覆寫這些表。

政黨代碼每屆重新編號，因此以「正規化後的名稱」為穩定鍵。
縣市對照處理 2010、2014 年升格與合併造成的名稱與轄區變化。
陣營分類（camp）為分析用的粗略標記，可在 CAMP 調整。
"""
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "db" / "elections.sqlite"

INDEPENDENT = {"無", "無黨籍及未經政黨推薦", "無黨籍"}
MANUAL_ALIAS = {"台灣綠黨": "綠黨"}  # 同一政黨更名；人工認定，需核對
CAMP = {  # 正規化名稱 -> 陣營（分析用，主觀分類）
    "中國國民黨": "藍", "親民黨": "藍", "新黨": "藍",
    "民主進步黨": "綠", "台灣團結聯盟": "綠", "時代力量": "綠", "台灣基進": "綠", "綠黨": "綠", "社會民主黨": "綠",
    "台灣民眾黨": "白",
}


def norm(name):
    n = re.sub(r"\s+", "", name or "")
    n = n.replace("臺", "台")
    return MANUAL_ALIAS.get(n, n)


# (原名稱, 生效日(含), 失效日(不含), 現行縣市, 關係)
CITY = "same"
COUNTY_RULES = [
    ("臺北市", None, None, "臺北市", "same"),
    ("臺北縣", None, "2010-11-27", "新北市", "predecessor"),
    ("新北市", "2010-11-27", None, "新北市", "renamed_upgraded"),
    ("桃園縣", None, "2014-11-29", "桃園市", "predecessor"),
    ("桃園市", "2014-11-29", None, "桃園市", "renamed_upgraded"),
    ("臺中縣", None, "2010-11-27", "臺中市", "predecessor_partial"),
    ("臺中市", None, "2010-11-27", "臺中市", "predecessor_partial"),
    ("臺中市", "2010-11-27", None, "臺中市", "merged"),
    ("臺南縣", None, "2010-11-27", "臺南市", "predecessor_partial"),
    ("臺南市", None, "2010-11-27", "臺南市", "predecessor_partial"),
    ("臺南市", "2010-11-27", None, "臺南市", "merged"),
    ("高雄縣", None, "2010-11-27", "高雄市", "predecessor_partial"),
    ("高雄市", None, "2010-11-27", "高雄市", "predecessor_partial"),
    ("高雄市", "2010-11-27", None, "高雄市", "merged"),
]
PLAIN = ["基隆市", "新竹市", "新竹縣", "苗栗縣", "彰化縣", "南投縣", "雲林縣", "嘉義市", "嘉義縣",
         "屏東縣", "宜蘭縣", "花蓮縣", "臺東縣", "澎湖縣", "金門縣", "連江縣"]
COUNTY_RULES += [(n, None, None, n, "same") for n in PLAIN]


def main():
    con = sqlite3.connect(DB)
    con.executescript("""
    DROP TABLE IF EXISTS party_canon; DROP TABLE IF EXISTS party_map;
    DROP TABLE IF EXISTS county; DROP TABLE IF EXISTS county_map;
    CREATE TABLE party_canon(party_key TEXT PRIMARY KEY, display_name TEXT, is_independent INTEGER, camp TEXT, manual_alias INTEGER);
    CREATE TABLE party_map(contest_id TEXT, party_code TEXT, party_key TEXT, raw_name TEXT);
    CREATE TABLE county(county_key TEXT PRIMARY KEY, kind TEXT);
    CREATE TABLE county_map(raw_name TEXT, valid_from TEXT, valid_to TEXT, county_key TEXT, relation TEXT);
    """)
    # 政黨：以各單位 party 表（代碼 -> 名稱）為準
    rows = con.execute("SELECT DISTINCT contest_id, party_code, party_name FROM party").fetchall()
    display = {}
    maps = []
    for cid, code, name in rows:
        key = "無黨" if name.strip() in INDEPENDENT else norm(name)
        display.setdefault(key, {}).setdefault(name.strip(), 0)
        display[key][name.strip()] += 1
        maps.append((cid, code, key, name))
    for key, names in display.items():
        disp = "無黨籍" if key == "無黨" else max(names, key=names.get)
        manual = int(any(k in MANUAL_ALIAS.values() and any(norm_raw in MANUAL_ALIAS for norm_raw in [re.sub(r"\s+", "", n).replace("臺", "台") for n in names]) for k in [key]))
        con.execute("INSERT INTO party_canon VALUES(?,?,?,?,?)",
                    (key, disp, int(key == "無黨"), CAMP.get(key), manual))
    con.executemany("INSERT INTO party_map VALUES(?,?,?,?)", maps)
    # 縣市
    keys = {r[3] for r in COUNTY_RULES}
    con.executemany("INSERT INTO county VALUES(?,?)", [(k, "市" if k.endswith("市") else "縣") for k in sorted(keys)])
    con.executemany("INSERT INTO county_map VALUES(?,?,?,?,?)", COUNTY_RULES)
    con.commit()
    n_party = con.execute("SELECT COUNT(*) FROM party_canon").fetchone()[0]
    # 檢查：候選人的政黨代碼是否都對得到
    miss = con.execute("""SELECT COUNT(*) FROM candidate ca LEFT JOIN party_map pm
        ON pm.contest_id=ca.contest_id AND pm.party_code=ca.party_code
        WHERE ca.party_code!='' AND pm.party_key IS NULL""").fetchone()[0]
    print(f"政黨 {n_party} 個；候選人對不到政黨：{miss}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
