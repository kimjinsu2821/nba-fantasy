# -*- coding: utf-8 -*-
"""collect_splits.py - 결장 시 수혜 선수 분석 (9카테고리 기준)
ESPN 박스스코어를 모아 '선수 X가 뛴 경기 vs 빠진 경기'에서 같은 팀 선수들의 기록 변화를 계산한다.
- 입력: ESPN 스코어보드/박스스코어 (최근 날짜만 새로 받고, 받은 경기는 data/box_cache.json에 저장)
- 출력: docs/splits.json (앱용), data/splits_report.txt (점검용)
기존 data.json / extra.json 은 건드리지 않는다.
"""
import json, os, sys, time, math, datetime
import requests

START = os.environ.get("SPLITS_START", "20261015")   # 시즌 시작 전 날짜부터 훑는다 (프리시즌은 걸러짐)
CACHE = "data/box_cache.json"
OUT = "docs/splits.json"
REPORT = "data/splits_report.txt"
KEY_MIN = 22.0        # 이 평균 출전 시간 이상이면 '핵심 선수'(결장 영향 분석 대상)
KEY_GAMES = 8         # 최소 출전 경기 수
LOW_SAMPLE = 3        # 결장 경기가 이만큼보다 적으면 '표본 부족' 표시
MIN_WITHOUT = 2       # 수혜 후보의 최소 '결장 시 출전 경기 수'
MIN_GAIN = 3.0        # 출전 시간이 이만큼(분) 이상 늘어난 선수만 후보
TOP_N = 6

H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
     "Accept": "application/json,*/*"}
BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
lines = []

def log(s=""):
    print(s)
    lines.append(str(s))

def get_json(url, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, headers=H, timeout=25)
            if r.status_code == 200:
                return r.json(), 200
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 + 3 * i)
                continue
            return None, r.status_code
        except Exception as e:
            time.sleep(2 + 2 * i)
            last = type(e).__name__
    return None, -1

def num(x, default=0.0):
    try:
        return float(x)
    except Exception:
        return default

def split_made(s):
    try:
        a, b = str(s).split("-")
        return float(a), float(b)
    except Exception:
        return 0.0, 0.0

def parse_game(j, ev_id, date):
    """박스스코어 -> 압축 기록. 못 읽으면 None."""
    teams = {}
    for t in (j.get("boxscore", {}) or {}).get("players", []) or []:
        tm = t.get("team") or {}
        tid = str(tm.get("id"))
        plist = []
        for blk in t.get("statistics", []) or []:
            labels = blk.get("labels") or blk.get("names") or []
            idx = {l: k for k, l in enumerate(labels)}
            for a in blk.get("athletes", []) or []:
                ath = a.get("athlete") or {}
                st = a.get("stats") or []
                row = {"id": str(ath.get("id")), "n": ath.get("displayName")}
                if a.get("didNotPlay") or not st or "MIN" not in idx:
                    row["m"] = 0
                    plist.append(row)
                    continue
                def g(l):
                    k = idx.get(l)
                    return st[k] if k is not None and k < len(st) else None
                mn = num(g("MIN"))
                fgm, fga = split_made(g("FG"))
                tpm, _ = split_made(g("3PT"))
                ftm, fta = split_made(g("FT"))
                row.update({"m": mn, "pts": num(g("PTS")), "reb": num(g("REB")), "ast": num(g("AST")),
                            "stl": num(g("STL")), "blk": num(g("BLK")), "to": num(g("TO")),
                            "tpm": tpm, "fgm": fgm, "fga": fga, "ftm": ftm, "fta": fta})
                plist.append(row)
        if plist:
            teams[tid] = {"ab": tm.get("abbreviation"), "nm": tm.get("displayName"), "p": plist}
    if len(teams) != 2:
        return None
    return {"id": str(ev_id), "date": date, "teams": teams}

def load_cache():
    if os.path.exists(CACHE):
        try:
            with open(CACHE, encoding="utf-8") as f:
                c = json.load(f)
            c.setdefault("games", {})
            c.setdefault("scanned", [])
            return c
        except Exception:
            pass
    return {"games": {}, "scanned": []}

def collect(cache):
    today = datetime.datetime.utcnow().date()
    d = datetime.datetime.strptime(START, "%Y%m%d").date()
    scanned = set(cache["scanned"])
    new_games = 0
    fails = 0
    sb_fail = 0
    skipped_incomplete = 0
    while d <= today:
        ds = d.strftime("%Y%m%d")
        recent = (today - d).days <= 2
        if ds in scanned and not recent:
            d += datetime.timedelta(days=1)
            continue
        j, code = get_json(BASE + "scoreboard?dates=" + ds)
        time.sleep(0.3)
        if j is None:
            sb_fail += 1
            log("  스코어보드 실패 %s (HTTP %s)" % (ds, code))
            if sb_fail >= 8:
                log("  스코어보드 실패가 계속되어 수집을 멈춤")
                break
            d += datetime.timedelta(days=1)
            continue
        all_done = True
        for ev in j.get("events", []) or []:
            eid = str(ev.get("id"))
            st = ((ev.get("status") or {}).get("type") or {})
            stype = (ev.get("season") or {}).get("type")
            if stype not in (None, 2):      # 정규시즌만 (2). 프리시즌(1), 플레이오프(3) 제외
                continue
            if not st.get("completed"):
                all_done = False
                skipped_incomplete += 1
                continue
            if eid in cache["games"]:
                continue
            sj, sc = get_json(BASE + "summary?event=" + eid)
            time.sleep(0.4)
            if sj is None:
                fails += 1
                log("  박스스코어 실패 %s (HTTP %s)" % (eid, sc))
                all_done = False
                if fails >= 10:
                    log("  박스스코어 실패가 계속되어 수집을 멈춤")
                    return new_games, fails
                continue
            g = parse_game(sj, eid, ds)
            if g is None:
                fails += 1
                log("  박스스코어 해석 실패 %s" % eid)
                all_done = False
                continue
            cache["games"][eid] = g
            new_games += 1
        if all_done and ds not in scanned:
            scanned.add(ds)
        cache["scanned"] = sorted(scanned)
        d += datetime.timedelta(days=1)
    cache["scanned"] = sorted(scanned)
    return new_games, fails

def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0

def stat_block(rows):
    n = len(rows)
    if n == 0:
        return None
    s = lambda k: sum(r.get(k, 0.0) for r in rows)
    fga, fta = s("fga"), s("fta")
    return {"min": round(s("m") / n, 1), "pts": round(s("pts") / n, 1), "reb": round(s("reb") / n, 1),
            "ast": round(s("ast") / n, 1), "stl": round(s("stl") / n, 1), "blk": round(s("blk") / n, 1),
            "to": round(s("to") / n, 1), "tpm": round(s("tpm") / n, 1),
            "fgp": round(s("fgm") / fga * 100, 1) if fga > 0 else None,
            "fga": round(fga / n, 1),
            "ftp": round(s("ftm") / fta * 100, 1) if fta > 0 else None,
            "fta": round(fta / n, 1)}

def analyze(cache):
    games = sorted(cache["games"].values(), key=lambda g: (g["date"], g["id"]))
    if not games:
        return None
    # 리그 평균 슈팅과 카테고리별 표준편차 (출전 15분 이상 선수-경기 기준)
    allrows = [p for g in games for t in g["teams"].values() for p in t["p"] if p.get("m", 0) >= 15]
    tfgm = sum(p["fgm"] for p in allrows); tfga = sum(p["fga"] for p in allrows)
    tftm = sum(p["ftm"] for p in allrows); tfta = sum(p["fta"] for p in allrows)
    lg_fg = tfgm / tfga if tfga else 0.47
    lg_ft = tftm / tfta if tfta else 0.78
    def sd(vals):
        if len(vals) < 2:
            return 1.0
        m = mean(vals)
        v = math.sqrt(sum((x - m) ** 2 for x in vals) / (len(vals) - 1))
        return v if v > 0 else 1.0
    SD = {k: sd([p[k] for p in allrows]) for k in ("pts", "reb", "ast", "stl", "blk", "to", "tpm")}
    SD["fg"] = sd([p["fgm"] - lg_fg * p["fga"] for p in allrows])
    SD["ft"] = sd([p["ftm"] - lg_ft * p["fta"] for p in allrows])

    # 팀별 경기 목록, 선수별 출전 기록
    team_games = {}     # tid -> [game]
    played = {}         # (tid, pid) -> {gid: row}
    names = {}
    last_team = {}      # pid -> (date, tid) 가장 최근 소속
    team_abbr = {}
    for g in games:
        for tid, t in g["teams"].items():
            team_games.setdefault(tid, []).append(g)
            team_abbr[tid] = t.get("ab")
            for p in t["p"]:
                names[p["id"]] = p.get("n")
                if p.get("m", 0) > 0:
                    played.setdefault((tid, p["id"]), {})[g["id"]] = p
                    if p["id"] not in last_team or (g["date"], g["id"]) >= last_team[p["id"]][0]:
                        last_team[p["id"]] = ((g["date"], g["id"]), tid)

    def score(w, wo):
        d = lambda k: (wo[k] - w[k])
        def imp(b, made, att, lg):
            return b[made] * 1.0, b[att]
        fg_w = (w["fgp"] or 0) / 100 * w["fga"] - lg_fg * w["fga"]
        fg_wo = (wo["fgp"] or 0) / 100 * wo["fga"] - lg_fg * wo["fga"]
        ft_w = (w["ftp"] or 0) / 100 * w["fta"] - lg_ft * w["fta"]
        ft_wo = (wo["ftp"] or 0) / 100 * wo["fta"] - lg_ft * wo["fta"]
        z = {"pts": d("pts") / SD["pts"], "reb": d("reb") / SD["reb"], "ast": d("ast") / SD["ast"],
             "stl": d("stl") / SD["stl"], "blk": d("blk") / SD["blk"], "tpm": d("tpm") / SD["tpm"],
             "to": -d("to") / SD["to"], "fg": (fg_wo - fg_w) / SD["fg"], "ft": (ft_wo - ft_w) / SD["ft"]}
        return sum(z.values()), z

    result = {}
    latest_date = games[-1]["date"]
    for (tid, xid), xrows in played.items():
        if len(xrows) < KEY_GAMES:
            continue
        xmin = mean([r["m"] for r in xrows.values()])
        if xmin < KEY_MIN:
            continue
        tg = team_games[tid]
        # 이 팀에서 뛴 구간 (트레이드로 팀을 옮긴 경우 옮기기 전까지만)
        dates = [g for g in tg if g["id"] in xrows]
        first_idx = tg.index(dates[0])
        last_idx = tg.index(dates[-1])
        if last_team.get(xid, (None, tid))[1] != tid:
            window = tg[first_idx:last_idx + 1]
        else:
            window = tg[first_idx:]
        absent_games = [g for g in window if g["id"] not in xrows]
        if not absent_games:
            continue
        absent_ids = set(g["id"] for g in absent_games)
        with_ids = set(g["id"] for g in window if g["id"] in xrows)
        # 최근 연속 결장 경기 수
        streak = 0
        for g in reversed(tg):
            if g["id"] in xrows or g not in window:
                break
            streak += 1
        cands = []
        for (tid2, yid), yrows in played.items():
            if tid2 != tid or yid == xid:
                continue
            w_rows = [r for gid, r in yrows.items() if gid in with_ids]
            wo_rows = [r for gid, r in yrows.items() if gid in absent_ids]
            if len(wo_rows) < MIN_WITHOUT or len(w_rows) < 2:
                continue
            w = stat_block(w_rows); wo = stat_block(wo_rows)
            gain_min = wo["min"] - w["min"]
            if gain_min < MIN_GAIN:
                continue
            sc, z = score(w, wo)
            if sc <= 0:
                continue
            season = stat_block(list(yrows.values()))
            cands.append({"id": yid, "name": names.get(yid), "nWith": len(w_rows), "nWithout": len(wo_rows),
                          "with": w, "without": wo, "season": {"min": season["min"], "games": len(yrows)},
                          "gainMin": round(gain_min, 1), "score": round(sc, 2),
                          "z": {k: round(v, 2) for k, v in z.items()}})
        cands.sort(key=lambda c: -c["score"])
        result[xid] = {"id": xid, "name": names.get(xid), "teamId": tid, "team": team_abbr.get(tid),
                       "played": len(with_ids), "absent": len(absent_games),
                       "avgMin": round(xmin, 1), "missedStreak": streak,
                       "lowSample": len(absent_games) < LOW_SAMPLE,
                       "beneficiaries": cands[:TOP_N]}
    meta = {"games": len(games), "lastGame": latest_date, "leagueFg": round(lg_fg, 3), "leagueFt": round(lg_ft, 3)}
    return result, meta

def main():
    os.makedirs("data", exist_ok=True)
    os.makedirs("docs", exist_ok=True)
    cache = load_cache()
    log("시작: 저장된 경기 %d개" % len(cache["games"]))
    status = {"collect": "ok", "analyze": "ok"}
    new_games, fails = 0, 0
    try:
        new_games, fails = collect(cache)
    except Exception as e:
        status["collect"] = "fail: %s %s" % (type(e).__name__, str(e)[:100])
        log("수집 중 오류: " + status["collect"])
    log("새로 받은 경기 %d개, 실패 %d개, 전체 %d개" % (new_games, fails, len(cache["games"])))
    if fails:
        status["collect"] = "partial (%d 실패)" % fails
    # 수집 결과(캐시) 저장
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
    try:
        out = analyze(cache)
    except Exception as e:
        out = None
        status["analyze"] = "fail: %s %s" % (type(e).__name__, str(e)[:100])
        log("분석 중 오류: " + status["analyze"])
    if out:
        result, meta = out
        doc = {"updated": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ"), "meta": meta,
               "thresholds": {"keyMin": KEY_MIN, "keyGames": KEY_GAMES, "lowSample": LOW_SAMPLE,
                              "minWithout": MIN_WITHOUT, "minGain": MIN_GAIN},
               "players": result}
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        log("분석 대상 핵심 선수(결장 경기 있음): %d명" % len(result))
        withb = [r for r in result.values() if r["beneficiaries"]]
        log("수혜 후보가 나온 선수: %d명" % len(withb))
        log("표본 부족(결장 %d경기 미만): %d명" % (LOW_SAMPLE, sum(1 for r in result.values() if r["lowSample"])))
        log("메타: %s" % json.dumps(meta, ensure_ascii=False))
        # 점검용 미리보기: 결장 경기가 많은 순 8명
        for r in sorted(result.values(), key=lambda r: -r["absent"])[:8]:
            log("  [%s] %s: 평균 %.1f분, 뛴 %d경기 / 결장 %d경기, 연속결장 %d" % (r["team"], r["name"], r["avgMin"], r["played"], r["absent"], r["missedStreak"]))
            for b in r["beneficiaries"][:3]:
                log("      -> %s 출전 %.1f->%.1f분, 득점 %.1f->%.1f, 결장시 %d경기, 점수 %.2f" % (
                    b["name"], b["with"]["min"], b["without"]["min"], b["with"]["pts"], b["without"]["pts"], b["nWithout"], b["score"]))
    else:
        if status["analyze"] == "ok":
            status["analyze"] = "경기 데이터 없음"
    log("상태: %s" % json.dumps(status, ensure_ascii=False))
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

if __name__ == "__main__":
    main()
