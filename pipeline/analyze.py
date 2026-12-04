"""階段 4、5：歸納分析與推估模型。讀取 export_site.py 匯出的 JSON，輸出 analysis.json 與 forecast.json。

只用標準函式庫。推估模型為「縣市層級」的歷史外推，不使用民調，也不是預測保證。
民調禁令：投開票日前 10 日起至投票結束，不輸出推估資料（forecast.json 內容改為 hidden）。
"""
import json
import math
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "site" / "public" / "data"
CAL = ROOT / "config" / "election_calendar.json"

DPP, KMT, TPP = "民主進步黨", "中國國民黨", "台灣民眾黨"


def load(name):
    return json.loads((DATA / "c" / f"{name}.json").read_text(encoding="utf-8"))


def meta():
    return json.loads((DATA / "meta.json").read_text(encoding="utf-8"))["contests"]


def county_votes(c):
    """總統或不分區：回傳 {縣市: {政黨鍵: 票}} 與各縣市有效票。"""
    sc = c["scopes"][0]
    parties = [r[2] or "其他" for r in sc["cands"]]
    out = defaultdict(lambda: defaultdict(int))
    for _, county, town, votes in c.get("towns", []):
        for p, v in zip(parties, votes):
            out[county][p] += v
    return out


def shares(d):
    tot = sum(d.values()) or 1
    return {k: v / tot for k, v in d.items()}


# ------------------------------------------------------------------ 分析
def analyze(contests):
    res = {"trends": {}, "county": {}, "swing": [], "strongholds": [], "incumbency": []}
    for cat, key in (("president", "president"), ("legislator_party_list", "party_list")):
        rows = []
        for m in contests:
            if m["cat"] != cat or not m["map"]:
                continue
            c = load(m["file"])
            sc = c["scopes"][0]
            tot = sum(r[3] for r in sc["cands"]) or 1
            by = defaultdict(float)
            for r in sc["cands"]:
                by[r[2] or "其他"] += r[3] / tot * 100
            rows.append({"date": m["date"], "year": m["year"], "shares": {k: round(v, 2) for k, v in by.items()},
                         "turnout": round(sc["cast"] / sc["electors"] * 100, 2) if sc["electors"] else None})
        res["trends"][key] = rows
    # 縣市層級：總統 民進黨 - 國民黨 差距
    pres = [m for m in contests if m["cat"] == "president" and m["map"]]
    cm = {}
    for m in pres:
        cv = county_votes(load(m["file"]))
        cm[m["year"]] = {k: round((shares(v).get(DPP, 0) - shares(v).get(KMT, 0)) * 100, 2) for k, v in cv.items()}
    res["county"] = {"president_margin_dpp_minus_kmt": cm}
    # 鄉鎮層級：2012–2024 總統（鄉鎮名稱在 2010 升格後穩定）
    tm = defaultdict(dict)
    for m in pres:
        if m["year"] < 2012:
            continue
        c = load(m["file"])
        sc = c["scopes"][0]
        order = [r[2] or "其他" for r in sc["cands"]]
        for _, county, town, votes in c["towns"]:
            tot = sum(votes) or 1
            d = dict(zip(order, votes))
            tm[(county, town)][m["year"]] = (d.get(DPP, 0) - d.get(KMT, 0)) / tot * 100
    years = sorted({y for v in tm.values() for y in v})
    for (county, town), v in tm.items():
        if all(y in v for y in years):
            res["swing"].append([county, town] + [round(v[y], 1) for y in years])
            signs = {x > 0 for x in v.values()}
            mean = sum(v.values()) / len(v)
            if len(signs) == 1 and abs(mean) >= 10:
                res["strongholds"].append([county, town, "綠" if mean > 0 else "藍", round(mean, 1)])
    res["swing_years"] = years
    res["strongholds"].sort(key=lambda x: -abs(x[3]))
    # 蟬聯：現任參選且當選比例
    for m in contests:
        if m["cat"] in ("county_mayor", "municipal_mayor", "township_mayor", "legislator_district"):
            c = load(m["file"])
            run = won = 0
            for sc in c["scopes"]:
                for r in sc["cands"]:
                    if r[5]:
                        run += 1
                        won += r[4]
            if run:
                res["incumbency"].append({"label": m["label"], "date": m["date"], "running": run, "won": won})
    res["incumbency"].sort(key=lambda x: (x["label"][5:], x["date"]))
    return res


# ------------------------------------------------------------------ 推估
def mean(xs):
    return sum(xs) / len(xs)


def fit_b(pairs):
    """pairs: [(x, y)] 為縣市相對全國的偏離；通過原點的最小平方斜率。"""
    sxx = sum(x * x for x, _ in pairs)
    return sum(x * y for x, y in pairs) / sxx if sxx else 0.0


def forecast(contests, today):
    """縣市相對全國的偏離（pp）外推；全國走勢以情境處理，不做點預測。

    只用 2004 年以後的總統選舉（2000 年以前有大型無黨籍候選人，兩黨得票不可比）。
    回溯驗證：預測第 t 屆只用 t 以前的資料。
    """
    pres = [m for m in contests if m["cat"] == "president" and m["map"] and m["year"] >= 2004]
    pres.sort(key=lambda m: m["date"])
    ser, nat = {}, {}
    for m in pres:
        cv = county_votes(load(m["file"]))
        ser[m["year"]] = {k: shares(v) for k, v in cv.items()}
        tot = defaultdict(int)
        for v in cv.values():
            for p, x in v.items():
                tot[p] += x
        nat[m["year"]] = shares(tot)
    years = sorted(ser)
    counties = sorted(set(ser[years[-1]]))
    parties = (DPP, KMT)

    def dev(y, c, party):
        return (ser[y][c].get(party, 0) - nat[y].get(party, 0)) * 100

    def pairs_before(i, party):
        out = []
        for j in range(1, i):
            a, b = years[j - 1], years[j]
            out += [(dev(a, c, party), dev(b, c, party)) for c in counties if c in ser[a] and c in ser[b]]
        return out

    errs = {"persistence": [], "shrinkage": []}
    backtest = []
    for i, y in enumerate(years):
        if i < 3:
            continue
        row = {"year": y}
        for party in parties:
            b_hat = fit_b(pairs_before(i, party))
            ep = [dev(years[i - 1], c, party) - dev(y, c, party) for c in counties]
            es = [b_hat * dev(years[i - 1], c, party) - dev(y, c, party) for c in counties]
            errs["persistence"] += ep
            errs["shrinkage"] += es
            row[party] = {"b": round(b_hat, 2), "mae_persistence": round(mean([abs(x) for x in ep]), 2),
                          "mae_shrinkage": round(mean([abs(x) for x in es]), 2)}
        backtest.append(row)
    rmse = {k: math.sqrt(mean([x * x for x in v])) for k, v in errs.items()}
    best = min(rmse, key=rmse.get)
    interval = 1.96 * rmse[best]
    nat_hist = [{"year": y, **{p: round(nat[y].get(p, 0) * 100, 1) for p in parties}} for y in years]
    nat_swing = [abs(nat[years[j]].get(p, 0) - nat[years[j - 1]].get(p, 0)) * 100 for j in range(1, len(years)) for p in parties]
    b_all = {p: round(fit_b(pairs_before(len(years), p)), 2) for p in parties}
    last = years[-1]
    rows = []
    for c in counties:
        row = {"county": c}
        for p in parties:
            bb = 1.0 if best == "persistence" else b_all[p]
            row[p] = round(bb * dev(last, c, p), 1)
        rows.append(row)
    return {"hidden": False, "target": "2028 總統選舉", "parties": list(parties), "model": best,
            "rmse": {k: round(v, 2) for k, v in rmse.items()}, "interval_pp": round(interval, 1),
            "b": b_all, "backtest": backtest, "national_history": nat_hist,
            "national_swing_mean_abs": round(mean(nat_swing), 1), "counties": rows, "years": years}


def in_ban(today, cal):
    for e in cal["upcoming"]:
        d = date.fromisoformat(e["date"])
        if d - timedelta(days=cal["poll_ban_days"]) <= today <= d:
            return e
    return None


def main():
    today = date.today()
    cal = json.loads(CAL.read_text(encoding="utf-8"))
    contests = meta()
    (DATA / "analysis.json").write_text(json.dumps(analyze(contests), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    ban = in_ban(today, cal)
    if ban:
        f = {"hidden": True}
        print("民調禁令期間，不輸出推估：", ban["name"])
    else:
        f = forecast(contests, today)
        print("推估模型：", f["model"], f["rmse"], "縣市偏離區間 ±", f["interval_pp"], "pp")
    (DATA / "forecast.json").write_text(json.dumps(f, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
