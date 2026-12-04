"""驗證 elections.sqlite：各層級得票加總 vs 全國有效票，以及已知結果比對。"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "db" / "elections.sqlite"
OUT = ROOT / "data" / "db" / "verify_report.md"
ORDER = ["station", "village", "town", "region"]  # 由細到粗

# 已知結果（中選會公布，得票數）：(contest_id, cand_no) -> (姓名, 票數)
KNOWN = {
    ("2024總統立委|總統", "1"): ("柯文哲", 3690466),
    ("2024總統立委|總統", "2"): ("賴清德", 5586019),
    ("2024總統立委|總統", "3"): ("侯友宜", 4671021),
    ("2020總統立委|總統", "3"): ("蔡英文", 8170231),
    ("2020總統立委|總統", "2"): ("韓國瑜", 5522119),
    ("2016總統立委|總統", "2"): ("蔡英文", 6894744),
    ("2016總統立委|總統", "1"): ("朱立倫", 3813365),
    ("20080322-總統", "2"): ("馬英九", 7659014),
    ("20080322-總統", "1"): ("謝長廷", 5444949),
}


def main():
    con = sqlite3.connect(DB)
    lines = ["# 驗證報告", "",
             "| 單位 | 類別 | 日期 | 全國有效票 | 最細完整層級 | 該層得票和 | 差異 | 判定 |",
             "|---|---|---|---|---|---|---|---|"]
    stat = {"OK": 0, "近似": 0, "不符": 0, "無基準": 0}
    for cid, cat, date in con.execute("SELECT contest_id,category,election_date FROM contest ORDER BY election_date,contest_id").fetchall():
        ref = con.execute("SELECT valid_votes FROM turnout WHERE contest_id=? AND prv='00' AND city='000' AND dept='00' AND town='000' AND village IN ('0000','0') LIMIT 1", (cid,)).fetchone()
        sums = {}
        for lv in ORDER:
            r = con.execute("SELECT SUM(votes) FROM vote WHERE contest_id=? AND level=? AND NOT (prv='00' AND city='000' AND dept='00')", (cid, lv)).fetchone()[0]
            if r:
                sums[lv] = r
        if not ref or not ref[0]:
            # 退而用 turnout 各區域層級加總（無全國列）
            ref_v = con.execute("SELECT SUM(valid_votes) FROM turnout WHERE contest_id=? AND level='region' AND NOT (prv='00')", (cid,)).fetchone()[0]
            ref_v = ref_v or None
        else:
            ref_v = ref[0]
        if ref_v is None or not sums:
            stat["無基準"] += 1
            lines.append(f"| {cid} | {cat} | {date} | - | - | - | - | 無基準 |")
            continue
        best = next((lv for lv in ORDER if lv in sums and sums[lv] == ref_v), None)
        if best:
            verdict, lv, s = "OK", best, sums[best]
        else:
            lv = next(l for l in ORDER if l in sums)
            s = sums[lv]
            near = min(sums.values(), key=lambda x: abs(x - ref_v))
            lv = [k for k, v in sums.items() if v == near][0]
            s = near
            verdict = "近似" if abs(s - ref_v) / ref_v < 0.001 else "不符"
        stat[verdict] += 1
        lines.append(f"| {cid} | {cat} | {date} | {ref_v:,} | {lv} | {s:,} | {s - ref_v:+,} | {verdict} |")
    lines += ["", f"統計：{stat}", "", "## 已知結果比對", "", "| 單位 | 候選人 | 預期 | 資料庫 | 結果 |", "|---|---|---|---|---|"]
    known_ok = 0
    for (cid, no), (name, exp) in KNOWN.items():
        got = con.execute("SELECT SUM(votes) FROM vote WHERE contest_id=? AND cand_no=? AND level='station' AND NOT (prv='00')", (cid, no)).fetchone()[0]
        got2 = con.execute("SELECT votes FROM vote WHERE contest_id=? AND cand_no=? AND prv='00' AND city='000' AND town='000' LIMIT 1", (cid, no)).fetchone()
        res = "OK" if got == exp else "不符"
        known_ok += res == "OK"
        lines.append(f"| {cid} | {name} | {exp:,} | 投開票所加總 {got if got is None else format(got, ',')} / 全國列 {got2[0] if got2 else '-'} | {res} |")
    lines.append(f"\n已知結果 {known_ok}/{len(KNOWN)} 相符")
    # 範圍鍵檢查：每筆投開票所得票都必須對到一位候選人，且候選人主鍵不重複
    orphan = con.execute("""SELECT v.contest_id, COUNT(*) FROM vote v LEFT JOIN candidate ca
        ON ca.contest_id=v.contest_id AND ca.cand_no=v.cand_no
        AND v.cand_scope = ca.prv||'|'||ca.city||'|'||ca.dept||'|'||ca.town||'|'||ca.village
        WHERE v.level='station' AND ca.cand_no IS NULL GROUP BY v.contest_id""").fetchall()
    dup = con.execute("""SELECT contest_id, COUNT(*) FROM (SELECT contest_id, prv, city, dept, town, village, cand_no, vice, COUNT(*) c
        FROM candidate GROUP BY 1,2,3,4,5,6,7,8 HAVING c>1) GROUP BY contest_id""").fetchall()
    lines += ["", "## 範圍鍵檢查", "", f"- 投開票所得票對不到候選人的單位：{len(orphan)} 個 {orphan[:10]}",
              f"- 候選人主鍵重複的單位：{len(dup)} 個 {dup[:10]}"]
    print("orphan units", len(orphan), orphan[:5], "dup units", len(dup), dup[:5])
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(stat, f"known {known_ok}/{len(KNOWN)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
