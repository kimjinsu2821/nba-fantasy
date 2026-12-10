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
PLAYERS_OUT = "docs/players_all.json"   # 전 선수 기록지 (앱 선수 탭/상세용)
MATCHUP_OUT = "docs/matchup.json"       # 팀별 허용 기록·슛 유형·포지션별 허용 기록·맞대결 (매치업 화면)
UPGRADE_MAX = 500     # 한 번 실행에서 예전 형식 경기를 다시 받는 최대 수
VS_OUT = "docs/vs.json"                 # 선수별 상대 팀 맞대결 누적 (상대 전적)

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
    has_or = False
    for t in (j.get("boxscore", {}) or {}).get("players", []) or []:
        tm = t.get("team") or {}
        tid = str(tm.get("id"))
        plist = []
        for blk in t.get("statistics", []) or []:
            labels = blk.get("labels") or blk.get("names") or []
            idx = {l: k for k, l in enumerate(labels)}
            if "OREB" in idx:
                has_or = True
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
                tpm, tpa = split_made(g("3PT"))
                ftm, fta = split_made(g("FT"))
                row.update({"m": mn, "pts": num(g("PTS")), "reb": num(g("REB")), "ast": num(g("AST")),
                            "stl": num(g("STL")), "blk": num(g("BLK")), "to": num(g("TO")),
                            "tpm": tpm, "tpa": tpa, "oreb": num(g("OREB")),
                            "fgm": fgm, "fga": fga, "ftm": ftm, "fta": fta})
                plist.append(row)
        if plist:
            teams[tid] = {"ab": tm.get("abbreviation"), "nm": tm.get("displayName"), "p": plist}
    if len(teams) != 2:
        return None
    return {"id": str(ev_id), "date": date, "teams": teams, "v": 2, "o": 1 if has_or else 0}

def load_cache():
    if os.path.exists(CACHE):
        try:
            with open(CACHE, encoding="utf-8") as f:
                c = json.load(f)
            c.setdefault("games", {})
            c.setdefault("scanned", [])
            c.setdefault("info", {})          # 경기별 홈/원정/점수
            c.setdefault("info_done", [])     # info를 채운 날짜
            return c
        except Exception:
            pass
    return {"games": {}, "scanned": [], "info": {}, "info_done": []}

def record_info(cache, ev):
    """끝난 경기의 홈/원정과 점수를 기록 (스코어보드 응답에서)"""
    try:
        comp = (ev.get("competitions") or [{}])[0]
        h = a = None
        sc = {}
        for cp in comp.get("competitors", []) or []:
            tid = str((cp.get("team") or {}).get("id"))
            if cp.get("homeAway") == "home":
                h = tid
            elif cp.get("homeAway") == "away":
                a = tid
            sc[tid] = int(float(cp.get("score")))
        if h and a and len(sc) == 2:
            cache.setdefault("info", {})[str(ev.get("id"))] = {"h": h, "a": a, "s": sc}
    except Exception:
        pass

def collect(cache):
    today = datetime.datetime.utcnow().date()
    d = datetime.datetime.strptime(START, "%Y%m%d").date()
    scanned = set(cache["scanned"])
    info_done = set(cache.get("info_done", []))
    new_games = 0
    fails = 0
    sb_fail = 0
    skipped_incomplete = 0
    while d <= today:
        ds = d.strftime("%Y%m%d")
        recent = (today - d).days <= 2
        if ds in scanned and not recent and ds in info_done:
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
            record_info(cache, ev)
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
        if all_done:
            info_done.add(ds)
        cache["scanned"] = sorted(scanned)
        cache["info_done"] = sorted(info_done)
        d += datetime.timedelta(days=1)
    cache["scanned"] = sorted(scanned)
    cache["info_done"] = sorted(info_done)
    return new_games, fails

def upgrade_cache(cache):
    """예전 형식(3점 시도·공격 리바운드가 없는)으로 저장된 경기를 다시 받아 채운다.
    실패하면 예전 기록을 그대로 두고, 다음 실행에서 다시 시도한다."""
    old = [g for g in cache["games"].values() if g.get("v") != 2]
    if not old:
        return 0, 0, 0
    log("예전 형식 경기 %d개를 다시 받아 3점 시도 등을 채웁니다" % len(old))
    done = fails = 0
    todo = sorted(old, key=lambda x: (x["date"], x["id"]))[:UPGRADE_MAX]
    for g in todo:
        sj, sc = get_json(BASE + "summary?event=" + g["id"])
        time.sleep(0.4)
        if sj is None:
            fails += 1
            if fails >= 10:
                log("  다시 받기 실패가 계속되어 멈춤 (다음 실행에서 이어서 받습니다)")
                break
            continue
        ng = parse_game(sj, g["id"], g["date"])
        if ng is None or set(ng["teams"].keys()) != set(g["teams"].keys()):
            fails += 1
            continue
        cache["games"][g["id"]] = ng
        done += 1
    left = sum(1 for g in cache["games"].values() if g.get("v") != 2)
    return done, fails, left

def fmt9(w, wo):
    """뛸 때 -> 빠졌을 때, 9카테고리 + 출전 시간"""
    def pc(v):
        return "-" if v is None else "%.1f%%" % v
    def f(k, lab):
        return "%s %.1f->%.1f" % (lab, w[k], wo[k])
    return " | ".join([
        f("min", "분"), "FG%% %s->%s" % (pc(w["fgp"]), pc(wo["fgp"])), "FT%% %s->%s" % (pc(w["ftp"]), pc(wo["ftp"])),
        f("tpm", "3점"), f("pts", "득점"), f("reb", "리바"), f("ast", "어시"),
        f("stl", "스틸"), f("blk", "블락"), f("to", "TO")])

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

def iso(ds):
    return "%s-%s-%s" % (ds[:4], ds[4:6], ds[6:])

def iv(x):
    try:
        f = float(x)
        return int(f) if f == int(f) else round(f, 1)
    except Exception:
        return 0

def fetch_rosters(cache):
    """각 팀 현재 로스터 (ESPN). 실패해도 박스스코어만으로 동작한다."""
    tids = set()
    for g in cache["games"].values():
        tids.update(g["teams"].keys())
    res = {}
    ok = 0
    for tid in sorted(tids, key=lambda x: int(x) if str(x).isdigit() else 0):
        j, code = get_json(BASE + "teams/%s/roster" % tid)
        time.sleep(0.3)
        if j is None:
            log("  로스터 실패 팀 %s (HTTP %s)" % (tid, code))
            continue
        items = []
        for x in j.get("athletes", []) or []:
            if isinstance(x, dict) and isinstance(x.get("items"), list):
                items.extend(x["items"])
            elif isinstance(x, dict):
                items.append(x)
        got = 0
        for a in items:
            pid = str(a.get("id") or "")
            if not pid:
                continue
            res[pid] = {"tid": str(tid), "n": a.get("displayName") or a.get("fullName"),
                        "p": (a.get("position") or {}).get("abbreviation"),
                        "a": a.get("age"), "h": a.get("displayHeight"), "w": a.get("displayWeight"),
                        "ph": (a.get("headshot") or {}).get("href")}
            got += 1
        if got:
            ok += 1
    return res, ok

def build_players(cache, rosters, roster_ok):
    """모든 선수의 시즌/최근5/최근10 평균과 최근 10경기 기록 (결장 경기는 분=0)"""
    games = sorted(cache["games"].values(), key=lambda g: (g["date"], g["id"]))
    if not games:
        return None
    info = cache.get("info", {})
    team_games, team_abbr, plog, names = {}, {}, {}, {}
    for g in games:
        for tid, t in g["teams"].items():
            team_games.setdefault(tid, []).append(g)
            team_abbr[tid] = t.get("ab")
            for p in t["p"]:
                names[p["id"]] = p.get("n")
                plog.setdefault(p["id"], []).append((g, tid, p))
    use_roster = roster_ok >= 25
    out = {}
    for pid in set(plog.keys()) | set(rosters.keys()):
        r = rosters.get(pid)
        lst = plog.get(pid, [])
        if r and (use_roster or not lst):
            tid = r["tid"]
        elif lst:
            tid = lst[-1][1]
        else:
            continue
        played = [x[2] for x in lst if x[2].get("m", 0) > 0]
        def blk(rows):
            if not rows:
                return None
            b = stat_block(rows)
            # 순서 고정 배열 (파일 크기 절약): min,pts,reb,ast,stl,blk,tpm,to,fgp,fga,ftp,fta,n
            return [b["min"], b["pts"], b["reb"], b["ast"], b["stl"], b["blk"], b["tpm"], b["to"],
                    b["fgp"], b["fga"], b["ftp"], b["fta"], len(rows)]
        s, l5, l10 = blk(played), blk(played[-5:]), blk(played[-10:])
        tg = team_games.get(tid, [])
        rows_by_gid = {g["id"]: row for (g, t2, row) in lst if t2 == tid}
        win = []
        for i, g in enumerate(tg):
            if g["id"] in rows_by_gid:
                win = tg[i:]
                break
        lg = []
        for g in reversed(win[-10:]):
            row = rows_by_gid.get(g["id"])
            other = [t for k, t in g["teams"].items() if k != tid]
            opp = other[0].get("ab") if other else None
            inf = info.get(g["id"])
            home, res = None, ""
            if inf:
                home = 1 if inf.get("h") == tid else 0
                sc = inf.get("s", {})
                mine = sc.get(tid)
                oth = [v for k, v in sc.items() if k != tid]
                if mine is not None and oth:
                    res = "%s %d-%d" % ("W" if mine > oth[0] else "L", mine, oth[0])
            if row and row.get("m", 0) > 0:
                lg.append([iso(g["date"]), opp, home, res, iv(row["m"]), iv(row["pts"]), iv(row["reb"]), iv(row["ast"]),
                           iv(row["stl"]), iv(row["blk"]), iv(row["tpm"]), iv(row["to"]),
                           iv(row["fgm"]), iv(row["fga"]), iv(row["ftm"]), iv(row["fta"])])
            else:
                lg.append([iso(g["date"]), opp, home, res, 0] + [0] * 11)
        name = names.get(pid) or (r or {}).get("n")
        photo = (r or {}).get("ph") or ("https://a.espncdn.com/i/headshots/nba/players/full/%s.png" % pid)
        out[pid] = {"n": name, "t": team_abbr.get(tid), "p": (r or {}).get("p"), "a": (r or {}).get("a"),
                    "h": (r or {}).get("h"), "w": (r or {}).get("w"), "ph": photo,
                    "r": 1 if (r or roster_ok < 28) else 0,
                    "g": len(played), "tg": len(win), "s": s, "l5": l5, "l10": l10, "lg": lg}
    return {"updated": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ"),
            "meta": {"games": len(games), "lastGame": games[-1]["date"], "rosterTeams": roster_ok},
            "players": out}

SUM_KEYS = ["m", "pts", "reb", "ast", "stl", "blk", "tpm", "to", "fgm", "fga", "ftm", "fta"]

GRP = {"PG": "G", "SG": "G", "G": "G", "SF": "W", "F": "W", "GF": "W", "PF": "B", "C": "B", "FC": "B"}
MX_KEYS = ["pts", "reb", "ast", "stl", "blk", "to", "tpm", "fgm", "fga", "ftm", "fta"]   # 모든 경기에 있는 항목
SH_KEYS = ["tpa", "tpm", "fga", "fgm", "fta", "oreb", "to"]                              # 3점 시도 등: 새 형식 경기에만 있음
GRP_KEYS = ["m", "pts", "reb", "ast", "stl", "blk", "to", "tpm", "fgm", "fga", "ftm", "fta"]

def perf_score(r):
    return r.get("pts", 0) + r.get("reb", 0) + r.get("ast", 0) + 2 * (r.get("stl", 0) + r.get("blk", 0)) - r.get("to", 0)

def build_matchup(cache, pos_map):
    """매치업 화면용 파일.
    - off: 그 팀 선수들이 낸 기록(경기당), al: 그 팀 상대 선수들이 낸 기록(경기당 = 허용 기록)
    - sh: 3점 시도·공격 리바운드가 있는 경기만으로 낸 슛 유형·경기 속도 (n = 그런 경기 수)
    - grp: 상대 선수를 포지션 그룹(G 가드 / W 윙 / B 빅맨)으로 나눈 허용 기록(경기당 합계, 분 포함)
    - h2h: 두 팀의 이번 시즌 맞대결과 활약 선수
    포지션은 ESPN 현재 로스터의 포지션이라, 로스터에 없는 선수는 그룹에서 빠진다(전체 기록에는 들어간다)."""
    games = sorted(cache["games"].values(), key=lambda g: (g["date"], g["id"]))
    info = cache.get("info", {})
    acc, h2h = {}, {}
    pos_min = pos_known = 0.0
    shot_games = 0
    for g in games:
        tl = list(g["teams"].items())
        if len(tl) != 2:
            continue
        v2 = g.get("v") == 2
        if v2:
            shot_games += 1
        sides = [(tid, t, [p for p in t["p"] if p.get("m", 0) > 0]) for tid, t in tl]
        for i in (0, 1):
            tid, t, rows = sides[i]
            otid, ot, orows = sides[1 - i]
            ab = t.get("ab")
            if not ab or not rows or not orows:
                continue
            a = acc.setdefault(ab, {"g": 0, "off": {}, "al": {}, "grp": {},
                                    "sn": 0, "pn": 0, "poss": 0.0, "so": {}, "sa": {}})
            a["g"] += 1
            own = {k: sum(r.get(k, 0.0) for r in rows) for k in MX_KEYS + SH_KEYS}
            opp = {k: sum(r.get(k, 0.0) for r in orows) for k in MX_KEYS + SH_KEYS}
            for k in MX_KEYS:
                a["off"][k] = a["off"].get(k, 0.0) + own[k]
                a["al"][k] = a["al"].get(k, 0.0) + opp[k]
            if v2:
                a["sn"] += 1
                for k in SH_KEYS:
                    a["so"][k] = a["so"].get(k, 0.0) + own[k]
                    a["sa"][k] = a["sa"].get(k, 0.0) + opp[k]
                if g.get("o"):
                    po = own["fga"] + 0.44 * own["fta"] - own["oreb"] + own["to"]
                    pp = opp["fga"] + 0.44 * opp["fta"] - opp["oreb"] + opp["to"]
                    a["poss"] += (po + pp) / 2.0
                    a["pn"] += 1
            for p in orows:
                pos_min += p["m"]
                gp = GRP.get(str(pos_map.get(p["id"]) or "").upper())
                if not gp:
                    continue
                pos_known += p["m"]
                d = a["grp"].setdefault(gp, {})
                for k in GRP_KEYS:
                    d[k] = d.get(k, 0.0) + p.get(k, 0.0)
        # 맞대결 기록
        ab0, ab1 = sides[0][1].get("ab"), sides[1][1].get("ab")
        inf = info.get(g["id"])
        if ab0 and ab1 and inf and sides[0][2] and sides[1][2]:
            sc = inf.get("s", {})
            tid2ab = {sides[0][0]: ab0, sides[1][0]: ab1}
            top = {}
            for tid, t, rows in sides:
                best = sorted(rows, key=lambda r: -perf_score(r))[:3]
                top[tid2ab[tid]] = [[r.get("n"), r["id"], iv(r["m"]), iv(r["pts"]), iv(r["reb"]), iv(r["ast"]),
                                     iv(r["stl"]), iv(r["blk"]), iv(r["tpm"]), iv(r["to"])] for r in best]
            key = "|".join(sorted([ab0, ab1]))
            h2h.setdefault(key, []).append({"d": g["date"], "h": tid2ab.get(inf.get("h")),
                                            "s": {tid2ab[k]: v for k, v in sc.items() if k in tid2ab}, "top": top})
    teams = {}
    for ab, a in acc.items():
        n = a["g"]
        if n < 1:
            continue
        t = {"g": n,
             "off": {k: round(v / n, 2) for k, v in a["off"].items()},
             "al": {k: round(v / n, 2) for k, v in a["al"].items()},
             "grp": {gp: {k: round(v / n, 2) for k, v in d.items()} for gp, d in a["grp"].items()}}
        sn = a["sn"]
        if sn >= 1:
            t["sh"] = {"n": sn, "pace": round(a["poss"] / a["pn"], 1) if a["pn"] else None,
                       "o": {k: round(v / sn, 2) for k, v in a["so"].items()},
                       "a": {k: round(v / sn, 2) for k, v in a["sa"].items()}}
        teams[ab] = t
    if not teams:
        return None
    for k in h2h:
        h2h[k].sort(key=lambda x: x["d"])
    meta = {"games": len(games), "lastGame": games[-1]["date"] if games else None,
            "shotGames": shot_games, "posCover": round(pos_known / pos_min, 3) if pos_min > 0 else 0}
    return {"updated": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ"), "meta": meta,
            "teams": teams, "h2h": h2h}

def build_vs(cache):
    """선수별 '상대 팀별 이번 시즌 맞대결 합계'. 행: [경기수, 분, 득점, 리바, 어시, 스틸, 블락, 3점, TO, FGM, FGA, FTM, FTA, 마지막 경기일]"""
    games = sorted(cache["games"].values(), key=lambda g: (g["date"], g["id"]))
    out = {}
    for g in games:
        for tid, t in g["teams"].items():
            others = [o for k, o in g["teams"].items() if k != tid]
            if not others:
                continue
            opp = others[0].get("ab")
            if not opp:
                continue
            for p in t["p"]:
                if p.get("m", 0) <= 0:
                    continue
                row = out.setdefault(p["id"], {}).setdefault(opp, [0] + [0.0] * 12 + [""])
                row[0] += 1
                for j, k in enumerate(SUM_KEYS):
                    row[1 + j] += p.get(k, 0.0)
                row[13] = g["date"]
    for pid, d in out.items():
        for opp, row in d.items():
            d[opp] = [row[0], round(row[1], 1)] + [iv(x) for x in row[2:13]] + [row[13]]
    if not out:
        return None
    return {"updated": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ"),
            "meta": {"games": len(games), "lastGame": games[-1]["date"] if games else None},
            "players": out}


def main():
    os.makedirs("data", exist_ok=True)
    os.makedirs("docs", exist_ok=True)
    cache = load_cache()
    log("시작: 저장된 경기 %d개" % len(cache["games"]))
    status = {"collect": "ok", "analyze": "ok", "players": "ok", "matchup": "ok", "vs": "ok"}
    new_games, fails = 0, 0
    try:
        new_games, fails = collect(cache)
    except Exception as e:
        status["collect"] = "fail: %s %s" % (type(e).__name__, str(e)[:100])
        log("수집 중 오류: " + status["collect"])
    log("새로 받은 경기 %d개, 실패 %d개, 전체 %d개" % (new_games, fails, len(cache["games"])))
    try:
        up_done, up_fail, up_left = upgrade_cache(cache)
        if up_done or up_fail or up_left:
            log("예전 형식 경기 다시 받기: 완료 %d개, 실패 %d개, 아직 남음 %d개" % (up_done, up_fail, up_left))
            if up_left:
                status["matchup"] = "3점 시도 미수집 경기 %d개 남음(다음 실행에서 이어서 받음)" % up_left
    except Exception as e:
        log("다시 받기 중 오류: %s %s" % (type(e).__name__, str(e)[:100]))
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
                log("      -> %s (결장시 %d경기, 점수 %.2f)" % (b["name"], b["nWithout"], b["score"]))
                log("         " + fmt9(b["with"], b["without"]))
    else:
        if status["analyze"] == "ok":
            status["analyze"] = "경기 데이터 없음"
    # 전 선수 기록지 (로스터 전체)
    pl = None
    try:
        rosters, rok = fetch_rosters(cache) if cache["games"] else ({}, 0)
        pl = build_players(cache, rosters, rok)
        if pl:
            with open(PLAYERS_OUT, "w", encoding="utf-8") as f:
                json.dump(pl, f, ensure_ascii=False, separators=(",", ":"))
            n_all = len(pl["players"])
            n_play = sum(1 for v in pl["players"].values() if v["g"] > 0)
            log("전 선수 기록지: %d명 (경기 기록 있음 %d명, 기록 없음 %d명), 로스터 수집 %d/30팀" % (n_all, n_play, n_all - n_play, rok))
            if rok < 25:
                status["players"] = "로스터 %d/30팀만 수집(박스스코어 기준으로 대체)" % rok
        else:
            status["players"] = "경기 데이터 없음"
    except Exception as e:
        status["players"] = "fail: %s %s" % (type(e).__name__, str(e)[:100])
        log("전 선수 기록지 오류: " + status["players"])
    # 매치업 파일 (팀별 허용 기록·슛 유형·포지션별 허용 기록·맞대결)
    try:
        pos_map = {}
        if pl:
            pos_map = {pid: v.get("p") for pid, v in pl["players"].items() if v.get("p")}
        mx = build_matchup(cache, pos_map)
        if mx:
            with open(MATCHUP_OUT, "w", encoding="utf-8") as f:
                json.dump(mx, f, ensure_ascii=False, separators=(",", ":"))
            gs = [v["g"] for v in mx["teams"].values()]
            m = mx["meta"]
            n_h2h = sum(len(v) for v in mx["h2h"].values())
            log("매치업 파일: %d팀 (팀당 %d~%d경기), 맞대결 기록 %d경기, 포지션 확인 비율 %.0f%%, 3점 시도 수집 경기 %d/%d, 파일 %d KB"
                % (len(mx["teams"]), min(gs), max(gs), n_h2h, m["posCover"] * 100, m["shotGames"], m["games"],
                   os.path.getsize(MATCHUP_OUT) // 1024))
            if m["shotGames"] < m["games"] and status["matchup"] == "ok":
                status["matchup"] = "3점 시도 미수집 경기 %d개" % (m["games"] - m["shotGames"])
            if m["posCover"] < 0.8:
                log("  주의: 포지션을 확인한 비율이 낮아 포지션별 허용 기록은 참고용입니다")
        else:
            status["matchup"] = "경기 데이터 없음"
    except Exception as e:
        status["matchup"] = "fail: %s %s" % (type(e).__name__, str(e)[:100])
        log("매치업 파일 오류: " + status["matchup"])
    # 선수별 상대 전적
    try:
        vs = build_vs(cache)
        if vs:
            with open(VS_OUT, "w", encoding="utf-8") as f:
                json.dump(vs, f, ensure_ascii=False, separators=(",", ":"))
            n_meet = sum(len(v) for v in vs["players"].values())
            log("상대 전적: 선수 %d명, 선수-상대 조합 %d개, 파일 %d KB" % (len(vs["players"]), n_meet, os.path.getsize(VS_OUT) // 1024))
        else:
            status["vs"] = "경기 데이터 없음"
    except Exception as e:
        status["vs"] = "fail: %s %s" % (type(e).__name__, str(e)[:100])
        log("상대 전적 오류: " + status["vs"])
    log("상태: %s" % json.dumps(status, ensure_ascii=False))
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

if __name__ == "__main__":
    main()
