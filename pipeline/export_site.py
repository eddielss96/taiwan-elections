"""把 elections.sqlite 匯出成靜態網站用的 JSON（site/public/data/）。

輸出：
  meta.json            單位清單與標籤
  parties.json         政黨鍵、名稱、陣營、顏色
  c/{id}.json          每個選舉單位的結果（各範圍候選人得票、可選的鄉鎮分項）
  s/{id}/{縣市}.json    投開票所明細（僅限總統、不分區、區域立委、縣市長與直轄市長）
  search.json          候選人搜尋索引
"""
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "db" / "elections.sqlite"
OUT = ROOT / "site" / "public" / "data"

CAT_LABEL = {
    "president": "總統副總統", "legislator_district": "立法委員（區域）", "legislator_mountain": "立法委員（山地原住民）",
    "legislator_plain": "立法委員（平地原住民）", "legislator_party_list": "立法委員（不分區政黨票）",
    "county_mayor": "縣市長", "municipal_mayor": "直轄市長",
    "county_council_district": "縣市議員（區域）", "county_council_mountain": "縣市議員（山地原住民）",
    "county_council_plain": "縣市議員（平地原住民）", "municipal_council_district": "直轄市議員（區域）",
    "municipal_council_mountain": "直轄市議員（山地原住民）", "municipal_council_plain": "直轄市議員（平地原住民）",
    "township_mayor": "鄉鎮市長", "district_chief_ab": "直轄市山地原住民區長", "village_chief": "村里長",
    "township_rep_district": "鄉鎮市民代表（區域）", "township_rep_plain": "鄉鎮市民代表（平地原住民）",
    "district_rep_ab": "直轄市山地原住民區民代表", "national_assembly_ordinary": "國民大會代表",
    "national_assembly_task": "任務型國民大會代表",
}
MAP_CATS = {"president", "legislator_party_list", "county_mayor", "municipal_mayor"}
STATION_CATS = {"president", "legislator_party_list", "legislator_district", "county_mayor", "municipal_mayor"}
LEVELS = ["station", "village", "town", "region"]

PARTY_COLORS = {  # 取自 dataviz 驗證過的類別色；其餘政黨用中性灰
    "中國國民黨": "#257de0", "民主進步黨": "#008a17", "台灣民眾黨": "#00b894",
    "親民黨": "#f47230", "新黨": "#f2a600", "時代力量": "#6a4ce2", "台灣團結聯盟": "#6aabf1",
}
NEUTRAL = "#8c8c8c"
SEARCH_SKIP = {"village_chief", "township_rep_district", "township_rep_plain", "district_rep_ab"}  # 人數過多，不進搜尋索引


def label_of(cat, note, d):
    base = CAT_LABEL.get(cat, cat)
    return f"{d[:4]} {base}"


def main():
    con = sqlite3.connect(DB)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "c").mkdir(exist_ok=True)
    cmap = con.execute("SELECT raw_name, valid_from, valid_to, county_key, relation FROM county_map").fetchall()

    def current_county(raw, d):
        for rn, vf, vt, key, rel in cmap:
            if rn == raw and (vf is None or d >= vf) and (vt is None or d < vt):
                return key
        return None

    pkeys = {}
    for cid, code, key in con.execute("SELECT contest_id, party_code, party_key FROM party_map"):
        pkeys[(cid, code)] = key
    pcanon = {k: (n, camp, ind) for k, n, camp, ind in con.execute("SELECT party_key, display_name, camp, is_independent FROM party_canon")}

    contests = con.execute("SELECT contest_id, category, election_date, rel_path, note FROM contest ORDER BY election_date, contest_id").fetchall()
    meta, used_parties, search = [], set(), []
    total_bytes = 0
    for cid, cat, d, rel, note in contests:
        safe = re.sub(r"[^\w\-|]", "_", cid).replace("|", "__")
        # 候選人（含副手）
        cands = defaultdict(dict)  # scope -> cand_no -> info
        vice = {}
        for r in con.execute("SELECT prv,city,dept,town,village,cand_no,name,party_code,incumbent,elected,vice,birth_year,sex FROM candidate WHERE contest_id=?", (cid,)):
            sc = "|".join(r[:5])
            no = r[5]
            if r[10] == "Y":
                vice[(sc, no)] = r[6]
                continue
            pk = pkeys.get((cid, r[7]), "無黨" if r[7] in ("", "99", "999") else None)
            cands[sc][no] = {"no": no, "name": r[6], "party": pk, "inc": r[8] == "Y", "won": r[9].strip() in ("*", "!") or r[9].strip() == "Y" and False, "by": r[11], "sex": r[12]}
            if pk:
                used_parties.add(pk)
        for sc, d2 in cands.items():
            for no, info in d2.items():
                v = vice.get((sc, no))
                if v:
                    info["vp"] = v
        # 當選標記：以得票表的 elected 欄為準
        won = set()
        for r in con.execute("SELECT cand_scope, cand_no FROM vote WHERE contest_id=? AND cand_scope IS NOT NULL AND TRIM(elected)!='' AND level IN ('region','town') GROUP BY 1,2", (cid,)):
            won.add((r[0], r[1]))
        # 取得最完整的層級
        sums = {lv: s for lv, s in con.execute("SELECT level, SUM(votes) FROM vote WHERE contest_id=? AND cand_scope IS NOT NULL GROUP BY level", (cid,))}
        if not sums:
            continue
        # region 層含全國與各縣市的彙總列，會重複計算；只有它是唯一層級時才採用
        fine = {lv: v for lv, v in sums.items() if lv != "region"}
        pool = fine or sums
        top = max(pool.values())
        level = next(lv for lv in LEVELS if pool.get(lv) == top)
        has_station = "station" in sums and sums["station"] == top
        votes = defaultdict(dict)
        for sc, no, v in con.execute("SELECT cand_scope, cand_no, SUM(votes) FROM vote WHERE contest_id=? AND level=? AND cand_scope IS NOT NULL GROUP BY 1,2", (cid, level)):
            votes[sc][no] = v
        # 範圍名稱
        names = {}
        for prv, city, dept, town, vil, nm in con.execute("SELECT prv,city,dept,town,village,name FROM area WHERE contest_id=?", (cid,)):
            names[(prv, city, dept, town, vil)] = nm.strip()
        # 投開票概況（按範圍加總）
        tur = {}
        rows_t = con.execute("SELECT prv,city,dept,town,village,valid_votes,invalid_votes,cast_votes,electors FROM turnout WHERE contest_id=? AND level=?", (cid, level)).fetchall()
        scopes_out = []
        scope_keys = sorted(cands.keys())
        ZERO = ("00", "000", "00", "000", "0000")
        exact, alt, masks = {}, {}, set()
        for sc in scope_keys:
            f = tuple(sc.split("|"))
            exact[f] = sc
            masks.add(tuple(v != z for v, z in zip(f, ZERO)))
            if f[2] != ZERO[2]:
                g = f[:2] + (ZERO[2],) + f[3:]
                alt.setdefault(g, sc)
                masks.add(tuple(v != z for v, z in zip(g, ZERO)))
        masks = sorted(masks, key=lambda m: -sum(m))
        agg = defaultdict(lambda: [0, 0, 0, 0])
        for r in rows_t:
            hit = None
            for table in (exact, alt):
                for m in masks:
                    k = tuple(v if keep else z for v, keep, z in zip(r[:5], m, ZERO))
                    if k in table:
                        hit = table[k]
                        break
                if hit:
                    break
            if hit:
                a = agg[hit]
                a[0] += r[5] or 0; a[1] += r[6] or 0; a[2] += r[7] or 0; a[3] += r[8] or 0
        for sc in scope_keys:
            f = sc.split("|")
            matched = sc in agg
            vt, ivt, ct, el = agg[sc] if matched else (0, 0, 0, 0)
            cl = sorted(cands[sc].values(), key=lambda x: int(x["no"]) if x["no"].isdigit() else 0)
            nm = names.get(tuple(f)) or names.get((f[0], f[1], "00", "000", "0000")) or ""
            if sc == "00|000|00|000|0000" or f[0] == "00":
                nm = "全國"
            county_name = names.get((f[0], f[1], "00", "000", "0000"), "")
            if f[3] != "000":
                tn = next((v for k, v in names.items() if k[0] == f[0] and k[1] == f[1] and k[3] == f[3] and k[4] == "0000"), "")
                nm = f"{county_name}{tn}" if f[4] == "0000" else f"{county_name}{tn}{names.get(tuple(f), '')}"
            elif f[2] != "00" and not nm.startswith(county_name):
                nm = f"{county_name}第{int(f[2])}選區" if cat.startswith(("legislator", "county_council", "municipal_council")) and not nm else nm
            rows = []
            for c in cl:
                v = votes[sc].get(c["no"], 0)
                rows.append([c["no"], c["name"] + (f" / {c['vp']}" if c.get("vp") else ""), c["party"], v,
                             1 if (sc, c["no"]) in won else 0, 1 if c["inc"] else 0, c.get("by")])
                if cat not in SEARCH_SKIP:
                    search.append([c["name"], c["party"] or "", safe, nm, d[:4], 1 if (sc, c["no"]) in won else 0])
            scopes_out.append({"id": sc, "name": nm, "county": county_name, "cands": rows,
                               "valid": vt if matched else sum(x[3] for x in rows), "invalid": ivt, "cast": ct, "electors": el})
        out = {"id": cid, "date": d, "cat": cat, "label": label_of(cat, note, d), "level": level, "station": has_station, "scopes": scopes_out}
        # 鄉鎮分項（供地圖）
        if cat in MAP_CATS and level in ("station", "village", "town"):
            tw = defaultdict(lambda: defaultdict(int))
            for sc, prv, city, town, no, v in con.execute("SELECT cand_scope, prv, city, town, cand_no, SUM(votes) FROM vote WHERE contest_id=? AND level=? AND cand_scope IS NOT NULL AND town!='000' GROUP BY 1,2,3,4,5", (cid, level)):
                tw[(sc, prv, city, town)][no] += v
            towns = []
            for (sc, prv, city, town), vs in tw.items():
                cn = names.get((prv, city, "00", "000", "0000"), "")
                tn = next((v for k, v in names.items() if k[0] == prv and k[1] == city and k[3] == town and k[4] == "0000"), "")
                order = [c["no"] for c in sorted(cands[sc].values(), key=lambda x: int(x["no"]) if x["no"].isdigit() else 0)]
                towns.append([sc, current_county(cn, d) or cn, tn, [vs.get(n, 0) for n in order]])
            out["towns"] = towns
        # 投開票所明細
        per_county = {}
        if has_station and cat in STATION_CATS:
            sd = OUT / "s" / safe
            sd.mkdir(parents=True, exist_ok=True)
            per_county = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: defaultdict(dict))))
            for sc, prv, city, town, vil, st, no, v in con.execute("SELECT cand_scope, prv, city, town, village, station, cand_no, votes FROM vote WHERE contest_id=? AND level='station' AND cand_scope IS NOT NULL", (cid,)):
                cn = names.get((prv, city, "00", "000", "0000"), "")
                key = current_county(cn, d) or cn or prv + city
                per_county[key][(sc, prv, city, town)][vil][st][no] = v
            for key, towns_d in per_county.items():
                arr = []
                for (sc, prv, city, town), vils in towns_d.items():
                    order = [c["no"] for c in sorted(cands[sc].values(), key=lambda x: int(x["no"]) if x["no"].isdigit() else 0)]
                    tn = next((v for k, v in names.items() if k[0] == prv and k[1] == city and k[3] == town and k[4] == "0000"), town)
                    vl = []
                    for vil, sts in sorted(vils.items()):
                        vn = names.get((prv, city, "00", town, vil)) or next((v for k, v in names.items() if k[0] == prv and k[1] == city and k[3] == town and k[4] == vil), vil)
                        vl.append([vn, [[st, [m.get(n, 0) for n in order]] for st, m in sorted(sts.items())]])
                    arr.append([sc, tn, vl])
                fs = json.dumps(arr, ensure_ascii=False, separators=(",", ":"))
                (sd / f"{re.sub(r'[^\w]', '_', key)}.json").write_text(fs, encoding="utf-8")
                total_bytes += len(fs.encode())
        out["stCounties"] = sorted(per_county.keys()) if (has_station and cat in STATION_CATS) else []
        s = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
        (OUT / "c" / f"{safe}.json").write_text(s, encoding="utf-8")
        total_bytes += len(s.encode())
        meta.append({"id": cid, "file": safe, "date": d, "year": int(d[:4]), "cat": cat, "label": out["label"],
                     "level": level, "station": has_station and cat in STATION_CATS, "map": cat in MAP_CATS and "towns" in out,
                     "scopes": len(scopes_out)})
        print(cid, len(scopes_out), "scopes", level, flush=True)
    parties = {}
    for k in used_parties:
        n, camp, ind = pcanon.get(k, (k, None, 0))
        parties[k] = {"name": n if k != "無黨" else "無黨籍", "camp": camp, "color": PARTY_COLORS.get(k, NEUTRAL)}
    parties.setdefault("無黨", {"name": "無黨籍", "camp": None, "color": NEUTRAL})
    (OUT / "parties.json").write_text(json.dumps(parties, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (OUT / "meta.json").write_text(json.dumps({"built": date.today().isoformat(), "contests": meta}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sj = json.dumps(search, ensure_ascii=False, separators=(",", ":"))
    (OUT / "search.json").write_text(sj, encoding="utf-8")
    print("總計約", round(total_bytes / 1e6, 1), "MB；搜尋索引", round(len(sj.encode()) / 1e6, 1), "MB")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
