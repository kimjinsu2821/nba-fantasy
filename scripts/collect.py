"""NBA 판타지 데이터 수집. 출처 하나가 실패해도 나머지는 계속 진행합니다."""
import os
import re
import json
import time
import datetime
import traceback
import unicodedata
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup, Comment

# ===== 설정 (여기만 고치면 됩니다) =====
# 항상 경기별 기록을 가져올 선수 (영어 이름, 악센트는 없어도 됩니다)
WATCH = ["Luka Doncic", "Victor Wembanyama", "Tyrese Haliburton", "Paolo Banchero"]
TOP_N = 60        # 평균 스탯 상위 몇 명의 경기별 기록을 가져올지
DAYS_AHEAD = 21   # 오늘부터 며칠 뒤까지 일정을 가져올지
BBR_SLEEP = 4     # Basketball-Reference 요청 사이 쉬는 시간(초). 줄이지 마세요.
SEASON = 2027     # 2026-27 시즌
# =====================================

UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}
YB = "https://sports.yahoo.com"
BBR = "https://www.basketball-reference.com"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
ET = ZoneInfo("America/New_York")
KST = ZoneInfo("Asia/Seoul")
OUT = "docs"

# (Yahoo 팀 주소, 이름, 코드(Basketball-Reference 기준), 별명)
TEAMS = [
    ("atlanta", "Atlanta Hawks", "ATL", "Hawks"),
    ("boston", "Boston Celtics", "BOS", "Celtics"),
    ("brooklyn", "Brooklyn Nets", "BRK", "Nets"),
    ("charlotte", "Charlotte Hornets", "CHO", "Hornets"),
    ("chicago", "Chicago Bulls", "CHI", "Bulls"),
    ("cleveland", "Cleveland Cavaliers", "CLE", "Cavaliers"),
    ("dallas", "Dallas Mavericks", "DAL", "Mavericks"),
    ("denver", "Denver Nuggets", "DEN", "Nuggets"),
    ("detroit", "Detroit Pistons", "DET", "Pistons"),
    ("golden-state", "Golden State Warriors", "GSW", "Warriors"),
    ("houston", "Houston Rockets", "HOU", "Rockets"),
    ("indiana", "Indiana Pacers", "IND", "Pacers"),
    ("la-clippers", "LA Clippers", "LAC", "Clippers"),
    ("la-lakers", "Los Angeles Lakers", "LAL", "Lakers"),
    ("memphis", "Memphis Grizzlies", "MEM", "Grizzlies"),
    ("miami", "Miami Heat", "MIA", "Heat"),
    ("milwaukee", "Milwaukee Bucks", "MIL", "Bucks"),
    ("minnesota", "Minnesota Timberwolves", "MIN", "Timberwolves"),
    ("new-orleans", "New Orleans Pelicans", "NOP", "Pelicans"),
    ("new-york", "New York Knicks", "NYK", "Knicks"),
    ("oklahoma-city", "Oklahoma City Thunder", "OKC", "Thunder"),
    ("orlando", "Orlando Magic", "ORL", "Magic"),
    ("philadelphia", "Philadelphia 76ers", "PHI", "76ers"),
    ("phoenix", "Phoenix Suns", "PHO", "Suns"),
    ("portland", "Portland Trail Blazers", "POR", "Trail Blazers"),
    ("sacramento", "Sacramento Kings", "SAC", "Kings"),
    ("san-antonio", "San Antonio Spurs", "SAS", "Spurs"),
    ("toronto", "Toronto Raptors", "TOR", "Raptors"),
    ("utah", "Utah Jazz", "UTA", "Jazz"),
    ("washington", "Washington Wizards", "WAS", "Wizards"),
]
NICK = [(re.compile(r"\b" + re.escape(t[3]) + r"\b", re.I), t[2]) for t in TEAMS]

REPORT = []
DEBUG = {"saved": False}


def log(msg):
    REPORT.append(msg)
    print(msg, flush=True)


def team_code(text):
    """글 안에서 가장 뒤에 나오는 팀 별명을 찾아 코드로 바꿉니다."""
    best, pos = None, -1
    for rx, code in NICK:
        last = None
        for m in rx.finditer(text or ""):
            last = m.start()
        if last is not None and last > pos:
            best, pos = code, last
    return best


def fetch(url, tries=3, wait=3):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=30)
            if r.status_code == 200:
                r.encoding = "utf-8"  # 글자 깨짐 방지
                return r
            last = "HTTP %s" % r.status_code
            if r.status_code in (403, 404, 429):
                break
        except Exception as e:
            last = "%s: %s" % (type(e).__name__, e)
        time.sleep(wait * (i + 1))
    raise RuntimeError("%s (%s)" % (last, url))


def norm(name):
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace("đ", "d").replace("ł", "l").replace("ø", "o")
    s = s.replace(".", "").replace("'", "").replace("’", "")
    parts = [p for p in re.split(r"[^a-z0-9]+", s) if p]
    parts = [p for p in parts if p not in ("jr", "sr", "ii", "iii", "iv", "v")]
    return " ".join(parts)


def clean(s):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", " ", s, flags=re.S)
    s = re.sub(r"<[^>]*>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def num(x):
    try:
        return float(x)
    except Exception:
        return None


def to_int(x):
    try:
        return int(x)
    except Exception:
        return None


def pick(d, *names):
    for n in names:
        v = d.get(n)
        if v not in (None, ""):
            return v
    return ""


# ---------------------------------------------------------------- 일정
def yahoo_day(d):
    html = fetch("%s/nba/schedule/?date=%s" % (YB, d)).text
    games = []
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S):
        try:
            data = json.loads(m.group(1))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for it in data.get("itemListElement", []):
            ev = it.get("item", {})
            a = team_code(ev.get("awayTeam", {}).get("name", ""))
            h = team_code(ev.get("homeTeam", {}).get("name", ""))
            if a and h:
                games.append({"away": a, "home": h})
    return games


def espn_day(d):
    data = fetch("%s/scoreboard?dates=%s&limit=100" % (ESPN, d.replace("-", ""))).json()
    out = []
    for ev in data.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        home = away = None
        for c in comp.get("competitors", []):
            t = c.get("team", {})
            code = team_code(t.get("displayName") or t.get("name") or "")
            if c.get("homeAway") == "home":
                home = code
            else:
                away = code
        if home and away:
            state = ((ev.get("status") or {}).get("type") or {}).get("state")
            out.append({"away": away, "home": home, "utc": ev.get("date"), "state": state})
    return out


def build_schedule(days):
    sched = {}
    y_ok = e_ok = 0
    notes = []
    for d in days:
        yg, eg = [], []
        try:
            yg = yahoo_day(d)
            y_ok += 1
        except Exception as e:
            notes.append("Yahoo %s 실패: %s" % (d, str(e)[:100]))
        time.sleep(1)
        try:
            eg = espn_day(d)
            e_ok += 1
        except Exception as e:
            notes.append("ESPN %s 실패: %s" % (d, str(e)[:100]))
        time.sleep(1)
        tmap = {(g["away"], g["home"]): g for g in eg}
        base = yg if yg else eg
        src = "yahoo" if yg else "espn"
        if yg and eg and len(yg) != len(eg):
            notes.append("%s 경기 수 다름: Yahoo %d, ESPN %d" % (d, len(yg), len(eg)))
        games = []
        for g in base:
            rec = {"away": g["away"], "home": g["home"], "src": src}
            e = tmap.get((g["away"], g["home"]))
            if e and e.get("utc"):
                try:
                    dt = datetime.datetime.fromisoformat(e["utc"].replace("Z", "+00:00"))
                    rec["et"] = dt.astimezone(ET).strftime("%H:%M")
                    rec["et_date"] = dt.astimezone(ET).strftime("%Y-%m-%d")
                    rec["kst"] = dt.astimezone(KST).strftime("%H:%M")
                    rec["kst_date"] = dt.astimezone(KST).strftime("%Y-%m-%d")
                    rec["state"] = e.get("state")
                except Exception:
                    pass
            games.append(rec)
        sched[d] = games
    total = sum(len(v) for v in sched.values())
    timed = sum(1 for v in sched.values() for g in v if g.get("et"))
    mism = sum(1 for d, v in sched.items() for g in v if g.get("et_date") and g["et_date"] != d)
    log("  일정: Yahoo %d/%d일, ESPN %d/%d일 성공, 총 %d경기, 시간 붙은 경기 %d, 날짜 불일치 %d" % (
        y_ok, len(days), e_ok, len(days), total, timed, mism))
    untimed = {d: sum(1 for g in v if not g.get("et")) for d, v in sched.items()}
    untimed = {d: n for d, n in untimed.items() if n}
    if untimed:
        log("    시간이 안 붙은 경기(날짜: 경기 수): %s" % untimed)
    for n in notes[:8]:
        log("    " + n)
    first = next((d for d in days if sched.get(d)), None)
    if first:
        log("    예시 %s: %s" % (first, sched[first][:3]))
    if total == 0:
        raise RuntimeError("일정이 하나도 없음")
    return sched


# ---------------------------------------------------------------- 부상
def yahoo_injuries():
    html = fetch("%s/nba/injuries/" % YB).text
    out = []
    tables = 0
    no_team = 0
    for m in re.finditer(r"<table", html):
        end = html.find("</table>", m.start())
        tb = html[m.start():end + 8]
        if "Status" not in tb:
            continue
        tables += 1
        before = clean(html[max(0, m.start() - 3000):m.start()])[-60:]
        team = team_code(before)
        if not team:
            no_team += 1
        soup = BeautifulSoup(tb, "html.parser")
        for tr in soup.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 4:
                continue
            name = ""
            for a in tds[0].find_all("a"):
                t = a.get_text(strip=True)
                if t:
                    name = t
                    break
            if not name:
                img = tds[0].find("img")
                name = img.get("alt", "") if img else ""
            pm = re.search(r"nba\.p\.(\d+)", str(tds[0]))
            if not name:
                continue
            out.append({
                "team": team, "name": name, "key": norm(name),
                "yid": pm.group(1) if pm else None,
                "pos": tds[1].get_text(strip=True),
                "status": tds[2].get_text(" ", strip=True),
                "date": tds[3].get_text(strip=True),
            })
    log("  부상: 팀 표 %d개, 선수 %d명, 팀을 못 찾은 표 %d개" % (tables, len(out), no_team))
    for x in out[:3]:
        log("    예시: %s" % x)
    if not out:
        raise RuntimeError("부상 선수를 하나도 못 찾음")
    return out


# ---------------------------------------------------------------- 로스터
def yahoo_roster(slug, code):
    soup = BeautifulSoup(fetch("%s/nba/teams/%s/roster/" % (YB, slug)).text, "html.parser")
    tb = soup.find("table")
    if tb is None:
        raise RuntimeError("표 없음")
    trs = tb.find_all("tr")
    heads = [c.get_text(" ", strip=True) for c in trs[0].find_all(["th", "td"])]
    out = []
    for tr in trs[1:]:
        cells = tr.find_all(["th", "td"])
        pid, name = None, ""
        for a in tr.find_all("a", href=re.compile(r"/nba/players/\d+")):
            if pid is None:
                pid = re.search(r"/nba/players/(\d+)", a["href"]).group(1)
            t = a.get_text(strip=True)
            if t and not name:
                name = t
        if not pid or not name:
            continue

        def cell(n):
            if n in heads:
                i = heads.index(n)
                if i < len(cells):
                    return cells[i].get_text(" ", strip=True)
            return ""

        out.append({"yid": pid, "name": name, "team": code, "no": cell("No"),
                    "pos": cell("P"), "ht": cell("Ht"), "wt": cell("Wt"), "age": cell("Age")})
    return out


def build_rosters():
    allr = []
    ok = 0
    fails = []
    for slug, full, code, nick in TEAMS:
        try:
            rs = yahoo_roster(slug, code)
            if rs:
                allr.extend(rs)
                ok += 1
            else:
                fails.append("%s: 선수 0명" % slug)
        except Exception as e:
            fails.append("%s: %s" % (slug, str(e)[:80]))
        time.sleep(1.5)
    log("  로스터: %d/30팀 성공, 선수 %d명" % (ok, len(allr)))
    for f in fails[:6]:
        log("    실패 " + f)
    if allr:
        log("    예시: %s" % allr[0])
    if not allr:
        raise RuntimeError("로스터를 하나도 못 가져옴")
    return allr


# ---------------------------------------------------------------- Basketball-Reference
def all_tables(soup):
    """페이지 안의 모든 표. 주석 속에 숨은 표도 포함합니다."""
    cands = list(soup.find_all("table"))
    for c in soup.find_all(string=lambda t: isinstance(t, Comment)):
        if "<table" in c:
            cands.extend(BeautifulSoup(c, "html.parser").find_all("table"))
    return cands


def find_table(soup, tid):
    for t in all_tables(soup):
        if t.get("id") == tid:
            return t
    return None


def row_dict(tr):
    return {c.get("data-stat"): c.get_text(strip=True)
            for c in tr.find_all(["th", "td"]) if c.get("data-stat")}


FIELDS = [
    ("pts", ("pts_per_g",)), ("reb", ("trb_per_g",)), ("ast", ("ast_per_g",)),
    ("stl", ("stl_per_g",)), ("blk", ("blk_per_g",)), ("tov", ("tov_per_g",)),
    ("tpm", ("fg3_per_g",)), ("fg_pct", ("fg_pct",)), ("ft_pct", ("ft_pct",)),
    ("mpg", ("mp_per_g",)),
]


def bbr_pergame():
    url = "%s/leagues/NBA_%d_per_game.html" % (BBR, SEASON)
    soup = BeautifulSoup(fetch(url, tries=1).text, "html.parser")
    tb = find_table(soup, "per_game_stats")
    if tb is None:
        raise RuntimeError("per_game_stats 표를 못 찾음")
    players = {}
    heads = None
    for tr in tb.find_all("tr"):
        if "thead" in (tr.get("class") or []):
            continue
        d = row_dict(tr)
        a = tr.find("a", href=re.compile(r"^/players/\w/\w+\.html"))
        if not d or not a:
            continue
        if heads is None:
            heads = list(d.keys())
        slug = re.search(r"/players/\w/(\w+)\.html", a["href"]).group(1)
        team = pick(d, "team_name_abbr", "team_id")
        if slug in players:
            if team and team != "TOT" and not re.match(r"^\dTM$", team):
                players[slug]["team"] = team
            continue
        rec = {"bbr": slug, "name": a.get_text(strip=True), "team": team,
               "age": to_int(pick(d, "age")), "pos": pick(d, "pos"),
               "g": to_int(pick(d, "games", "g"))}
        for key, names in FIELDS:
            v = num(pick(d, *names))
            if v is not None and key in ("fg_pct", "ft_pct"):
                v = round(v * 100, 1)
            rec[key] = v
        players[slug] = rec
    if not players:
        raise RuntimeError("선수 줄을 하나도 못 읽음")
    return players, heads


def parse_min(s):
    if not s:
        return None
    m = re.match(r"(\d+):(\d+)", s)
    if m:
        return round(int(m.group(1)) + int(m.group(2)) / 60, 1)
    return num(s)


def find_gamelog_table(soup):
    """표 이름이 달라도 '날짜'와 '득점' 칸이 있는 표를 찾습니다."""
    cands = all_tables(soup)
    ids = [t.get("id") for t in cands]
    for want in ("pgl_basic", "player_game_log_reg", "game_log_reg"):
        for t in cands:
            if t.get("id") == want:
                return t, ids
    for t in cands:
        tid = t.get("id") or ""
        if "playoff" in tid:
            continue
        if t.find(attrs={"data-stat": "pts"}) is not None and \
                t.find(attrs={"data-stat": ["date", "date_game"]}) is not None:
            return t, ids
    return None, ids


def bbr_gamelog(slug):
    url = "%s/players/%s/%s/gamelog/%d" % (BBR, slug[0], slug, SEASON)
    html = fetch(url, tries=1).text
    soup = BeautifulSoup(html, "html.parser")
    tb, ids = find_gamelog_table(soup)
    if tb is None:
        if not DEBUG["saved"]:
            DEBUG["saved"] = True
            try:
                os.makedirs(OUT, exist_ok=True)
                with open(os.path.join(OUT, "debug_gamelog.txt"), "w", encoding="utf-8") as f:
                    f.write(url + "\n\n" + html[:15000])
            except Exception:
                pass
        title = soup.title.get_text(strip=True)[:60] if soup.title else ""
        raise RuntimeError("경기 표 없음. 페이지제목=%s, 길이=%d, 표 이름들=%s" % (title, len(html), ids[:8]))
    games = []
    for tr in tb.find_all("tr"):
        if "thead" in (tr.get("class") or []):
            continue
        d = row_dict(tr)
        date = pick(d, "date", "date_game")
        mp = pick(d, "mp")
        if not date or ":" not in mp:
            continue
        fgm, fga = to_int(pick(d, "fg")), to_int(pick(d, "fga"))
        ftm, fta = to_int(pick(d, "ft")), to_int(pick(d, "fta"))
        games.append({
            "date": date, "opp": pick(d, "opp_name_abbr", "opp_id"),
            "home": pick(d, "game_location") != "@",
            "res": pick(d, "game_result"), "min": parse_min(mp),
            "pts": to_int(pick(d, "pts")), "reb": to_int(pick(d, "trb")),
            "ast": to_int(pick(d, "ast")), "stl": to_int(pick(d, "stl")),
            "blk": to_int(pick(d, "blk")), "tov": to_int(pick(d, "tov")),
            "tpm": to_int(pick(d, "fg3")), "fgm": fgm, "fga": fga, "ftm": ftm, "fta": fta,
            "fg_pct": round(fgm * 100 / fga, 1) if fga else None,
            "ft_pct": round(ftm * 100 / fta, 1) if fta else None,
        })
    if not games:
        raise RuntimeError("표는 찾았지만 경기 줄이 0개. 표 이름=%s, 칸=%s" % (
            tb.get("id"), list(row_dict(tb.find("tr", recursive=True) or tb).keys())[:12]))
    games.reverse()  # 최신 경기가 맨 앞
    return games


def avg_games(gs):
    if not gs:
        return None

    def m(k):
        v = [g[k] for g in gs if g.get(k) is not None]
        return round(sum(v) / len(v), 1) if v else None

    fga = sum(g.get("fga") or 0 for g in gs)
    fta = sum(g.get("fta") or 0 for g in gs)
    return {
        "n": len(gs), "min": m("min"), "pts": m("pts"), "reb": m("reb"), "ast": m("ast"),
        "stl": m("stl"), "blk": m("blk"), "tov": m("tov"), "tpm": m("tpm"),
        "fg_pct": round(sum(g.get("fgm") or 0 for g in gs) * 100 / fga, 1) if fga else None,
        "ft_pct": round(sum(g.get("ftm") or 0 for g in gs) * 100 / fta, 1) if fta else None,
    }


def pick_players(bbr):
    pool = [p for p in bbr.values() if (p.get("g") or 0) >= 3 and (p.get("mpg") or 0) >= 15]
    if not pool:
        pool = list(bbr.values())
    cats = [("pts", 1), ("reb", 1), ("ast", 1), ("stl", 1), ("blk", 1), ("tpm", 1), ("tov", -1)]
    st = {}
    for k, _ in cats:
        vals = [p[k] for p in pool if p.get(k) is not None]
        if not vals:
            continue
        mean = sum(vals) / len(vals)
        sd = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5 or 1
        st[k] = (mean, sd)
    for p in pool:
        p["z"] = sum(sg * ((p.get(k) or 0) - st[k][0]) / st[k][1] for k, sg in cats if k in st)
    top = [p["bbr"] for p in sorted(pool, key=lambda p: -p["z"])[:TOP_N]]
    bykey = {norm(p["name"]): p["bbr"] for p in bbr.values()}
    missing = []
    for w in WATCH:
        s = bykey.get(norm(w))
        if s is None:
            missing.append(w)
        elif s not in top:
            top.append(s)
    return top, missing


# ---------------------------------------------------------------- 메인
def load_old():
    try:
        with open(os.path.join(OUT, "data.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def main():
    os.makedirs(OUT, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    today = now.astimezone(ET).date()
    days = [(today + datetime.timedelta(days=i)).isoformat() for i in range(-1, DAYS_AHEAD + 1)]
    log("수집 시작(UTC) %s / 미국 동부 기준 오늘 %s" % (now.isoformat(timespec="seconds"), today))
    old = load_old()
    status = {}
    data = {
        "generated_utc": now.isoformat(timespec="seconds"),
        "generated_kst": now.astimezone(KST).strftime("%Y-%m-%d %H:%M"),
        "today_et": today.isoformat(),
        "teams": {t[2]: {"name": t[1], "slug": t[0]} for t in TEAMS},
    }

    # 1. 일정
    log("[1] 일정")
    try:
        data["schedule"] = build_schedule(days)
        status["schedule"] = "ok"
    except Exception as e:
        log("  실패: %s" % e)
        data["schedule"] = old.get("schedule", {})
        status["schedule"] = "stale" if data["schedule"] else "fail"

    # 2. 부상
    log("[2] 부상")
    try:
        data["injuries"] = yahoo_injuries()
        status["injuries"] = "ok"
    except Exception as e:
        log("  실패: %s" % e)
        data["injuries"] = old.get("injuries", [])
        status["injuries"] = "stale" if data["injuries"] else "fail"

    # 3. 로스터
    log("[3] 로스터(나이, 키, 몸무게)")
    roster = []
    try:
        roster = build_rosters()
        status["roster"] = "ok"
    except Exception as e:
        log("  실패: %s" % e)
        status["roster"] = "fail"
    rkey = {norm(r["name"]): r for r in roster}

    # 4. 평균 스탯
    log("[4] 평균 스탯(Basketball-Reference)")
    bbr = None
    try:
        bbr, heads = bbr_pergame()
        log("  선수 %d명" % len(bbr))
        status["averages"] = "ok"
    except Exception as e:
        log("  실패: %s" % e)
        status["averages"] = "stale" if old.get("players") else "fail"

    if bbr:
        matched = 0
        unmatched = []
        for p in bbr.values():
            p["key"] = norm(p["name"])
            r = rkey.get(p["key"])
            if r:
                matched += 1
                p["yid"], p["ht"], p["wt"] = r["yid"], r["ht"], r["wt"]
                if not p.get("pos"):
                    p["pos"] = r["pos"]
                if p.get("age") is None:
                    p["age"] = to_int(r["age"])
            elif (p.get("mpg") or 0) >= 15:
                unmatched.append(p["name"])
        if roster:
            log("  로스터와 이름이 맞은 선수 %d/%d, 못 맞춘(15분 이상 뛰는) 선수 %d명: %s" % (
                matched, len(bbr), len(unmatched), unmatched[:10]))

        # 5. 경기별 기록
        log("[5] 경기별 기록(Basketball-Reference)")
        sel, missing = pick_players(bbr)
        if missing:
            log("  WATCH에서 못 찾은 이름: %s" % missing)
        old_by = {p.get("bbr"): p for p in old.get("players", [])}
        ok, fails, stopped = 0, [], False
        streak = 0
        for i, slug in enumerate(sel):
            p = bbr[slug]
            try:
                games = bbr_gamelog(slug)
                p["log"] = games[:10]
                p["last5"] = avg_games(games[:5])
                p["last10"] = avg_games(games[:10])
                p["n_games"] = len(games)
                ok += 1
                streak = 0
            except Exception as e:
                msg = str(e)
                streak += 1
                fails.append("%s: %s" % (p["name"], msg[:220]))
                prev = old_by.get(slug)
                if prev and prev.get("log"):
                    p["log"], p["last5"], p["last10"] = prev["log"], prev.get("last5"), prev.get("last10")
                    p["log_stale"] = True
                if "429" in msg:
                    stopped = True
                    log("  요청 제한(429)이 걸려 여기서 멈춤: %d번째" % (i + 1))
                    break
                if ok == 0 and streak >= 3:
                    stopped = True
                    log("  처음 3명이 연속으로 실패해서 여기서 멈춤(원인 확인용)")
                    break
            time.sleep(BBR_SLEEP)
        log("  경기별 기록: 대상 %d명, 성공 %d명, 실패 %d명%s" % (
            len(sel), ok, len(fails), " (중간에 멈춤)" if stopped else ""))
        for f in fails[:4]:
            log("    실패 " + f)
        sample = next((bbr[s] for s in sel if bbr[s].get("log")), None)
        if sample:
            log("    예시 %s 최근 2경기: %s" % (sample["name"], sample["log"][:2]))
            log("    예시 평균: 시즌 %s / 최근10 %s" % (
                {k: sample.get(k) for k in ("g", "pts", "reb", "ast", "fg_pct")}, sample.get("last10")))
        for p in bbr.values():
            p.pop("z", None)
        data["players"] = sorted(bbr.values(), key=lambda p: -(p.get("pts") or 0))
        status["gamelog"] = "ok" if ok and not fails else ("partial" if ok else "fail")
    else:
        data["players"] = old.get("players", [])
        status["gamelog"] = "skipped"

    data["status"] = status
    with open(os.path.join(OUT, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    log("")
    log("최종 상태: %s" % status)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("치명적 오류:\n" + traceback.format_exc()[-1500:])
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(REPORT))
