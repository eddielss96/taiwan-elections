"""把 fetch_cec.py 抓下來的 JSON 匯入 elections.sqlite（與 ingest.py 同一組資料表）。

代碼對應：JSON 的 area_code（選區）→ 資料表 dept；dept_code（鄉鎮市區）→ town；li_code → village；tbox_no → station。
用法：python pipeline/ingest_cec.py --year 2026   （可重複執行，會先刪除該年度由此程式匯入的單位）
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "db" / "elections.sqlite"
RAW = ROOT / "data" / "raw" / "cec" / "static" / "elections"

SUBJECT_CAT = {
    ("C1", "00"): "municipal_mayor", ("C2", "00"): "county_mayor",
    ("T1", "T1"): "municipal_council_district", ("T1", "T2"): "municipal_council_plain", ("T1", "T3"): "municipal_council_mountain",
    ("T2", "T1"): "county_council_district", ("T2", "T2"): "county_council_plain", ("T2", "T3"): "county_council_mountain",
    ("D2", "00"): "township_mayor", ("D1", "00"): "district_chief_ab",
    ("R2", "R1"): "township_rep_district", ("R2", "R2"): "township_rep_plain", ("R1", "R3"): "district_rep_ab",
    ("V0", "00"): "village_chief", ("P0", "00"): "president",
    ("L0", "L1"): "legislator_district", ("L0", "L2"): "legislator_plain", ("L0", "L3"): "legislator_mountain",
    ("L0", "L4"): "legislator_party_list",
}


def scope_of(sub, r):
    """候選人的選舉範圍：依選舉種類截斷代碼（資料表欄位順序 prv, city, 選區, 鄉鎮, 村里）。"""
    p, c, a, d, l = r["prv_code"], r["city_code"], r["area_code"], r["dept_code"], r["li_code"]
    if sub in ("C1", "C2", "P0"):
        return (p, c, "00", "000", "0000")
    if sub in ("T1", "T2", "L0"):
        return (p, c, a, "000", "0000")
    if sub in ("D1", "D2"):
        return (p, c, "00", d, "0000")
    if sub in ("R1", "R2"):
        return (p, c, a, d, "0000")
    return (p, c, "00", d, l)  # V0


ZERO = ("00", "000", "00", "000", "0000")
REQUIRED = {"C1": (0,), "C2": (0,), "P0": (), "T1": (0, 2), "T2": (0, 2), "L0": (0, 2),
            "D1": (0, 3), "D2": (0, 3), "R1": (0, 2, 3), "R2": (0, 2, 3), "V0": (0, 3, 4)}


def scope_ok(sub, sc):
    """代碼足以構成完整的候選人範圍（不是跨範圍的彙總列）。"""
    return all(sc[i] != ZERO[i] for i in REQUIRED[sub])


def level_of(r):
    if r["tbox_no"] not in ("", "0000", None):
        return "station"
    if r["li_code"] != "0000":
        return "village"
    if r["dept_code"] != "000":
        return "town"
    return "region"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", required=True)
    a = ap.parse_args()
    con = sqlite3.connect(DB)
    # 取得 theme 清單（日期、名稱）
    themes = {}
    for f in (RAW / "list").glob("ELC_*.json"):
        for grp in json.loads(f.read_text(encoding="utf-8")):
            for t in grp["theme_items"]:
                themes[t["theme_id"]] = t
    old = [r[0] for r in con.execute("SELECT contest_id FROM contest WHERE contest_id LIKE ?", (f"CEC{a.year}|%",))]
    for cid in old:
        for tb in ("party", "area", "candidate", "turnout", "vote", "nominee"):
            con.execute(f"DELETE FROM {tb} WHERE contest_id=?", (cid,))
        con.execute("DELETE FROM contest WHERE contest_id=?", (cid,))
    n_contest = 0
    base = RAW / "data" / "tickets" / "ELC"
    for sub_dir in sorted(base.glob("*")):
        for leg_dir in sorted(sub_dir.glob("*")):
            for th_dir in sorted(leg_dir.glob("*")):
                t = themes.get(th_dir.name)
                if not t or not str(t["vote_date"]).startswith(a.year):
                    continue
                sub, leg = sub_dir.name, leg_dir.name
                cat = SUBJECT_CAT.get((sub, leg))
                if not cat:
                    print("未對應類別", sub, leg)
                    continue
                cid = f"CEC{a.year}|{sub}|{leg}"
                con.execute("INSERT INTO contest(contest_id,rel_path,category,election_date,year,date_assumed,note) VALUES(?,?,?,?,?,0,?)",
                            (cid, f"cec/{sub}/{leg}/{th_dir.name}", cat, t["vote_date"], int(t["vote_date"][:4]), t["theme_name"]))
                seen_v, seen_c, seen_p, seen_a = set(), set(), set(), set()
                parties = {}
                for f in sorted(th_dir.rglob("*.json")):
                    for rows in json.loads(f.read_bytes()).values():
                        for r in rows:
                            dept = r["area_code"]
                            key = (r["prv_code"], r["city_code"], dept, r["dept_code"], r["li_code"], r["tbox_no"])
                            lv = level_of(r)
                            sc = scope_of(sub, r)
                            ck = sc + (str(r["cand_no"]),)
                            ok = scope_ok(sub, sc)
                            if ok and ck not in seen_c:
                                seen_c.add(ck)
                                con.execute("INSERT INTO candidate VALUES(" + ",".join("?" * 18) + ")", (
                                    cid, sc[0], sc[1], sc[2], sc[3], sc[4], str(r["cand_no"]), r["cand_name"],
                                    str(r["party_code"]), r["cand_sex"], None, to_int(r["cand_birthyear"]), None, "",
                                    r["cand_edu"], r["is_current"], r["is_victor"].strip(), r["is_vice"].strip()))
                                parties[str(r["party_code"])] = r["party_name"]
                            vk = key + (r["cand_no"],)
                            if vk not in seen_v:
                                seen_v.add(vk)
                                con.execute("INSERT INTO vote VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                                    cid, r["prv_code"], r["city_code"], dept, r["dept_code"], r["li_code"],
                                    r["tbox_no"], lv, str(r["cand_no"]), r["ticket_num"], r["ticket_percent"],
                                    r["is_victor"].strip(), "|".join(sc) if ok else None))
                for code, name in parties.items():
                    con.execute("INSERT INTO party VALUES(?,?,?)", (cid, code, name))
                # 概況
                pdir = RAW / "data" / "profiles" / "ELC" / sub / leg / th_dir.name
                for f in sorted(pdir.rglob("*.json")):
                    for rows in json.loads(f.read_bytes()).values():
                        for r in rows:
                            dept = r["area_code"]
                            key = (r["prv_code"], r["city_code"], dept, r["dept_code"], r["li_code"], r["tbox_no"])
                            if key in seen_p:
                                continue
                            seen_p.add(key)
                            con.execute("INSERT INTO turnout VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                                cid, r["prv_code"], r["city_code"], dept, r["dept_code"], r["li_code"], r["tbox_no"],
                                level_of(r), r["valid_ticket"], r["invalid_ticket"], r["vote_ticket"],
                                r["votable_population"], r["population"], r["vote_to_elect"],
                                None, None, None, None, None, None, None, None))
                # 區域名稱
                adir = RAW / "data" / "areas" / "ELC" / sub / leg / th_dir.name
                for f in sorted(adir.rglob("*.json")):
                    for rows in json.loads(f.read_bytes()).values():
                        for r in rows:
                            k = (r["prv_code"], r["city_code"], r["area_code"], r["dept_code"], r["li_code"])
                            if k not in seen_a:
                                seen_a.add(k)
                                con.execute("INSERT INTO area VALUES(?,?,?,?,?,?,?)",
                                            (cid, k[0], k[1], k[2], k[3], k[4], r["area_name"]))
                n_contest += 1
                print(cid, t["theme_name"], "票數列", len(seen_v), "概況列", len(seen_p), flush=True)
    con.commit()
    print("匯入單位", n_contest)


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
