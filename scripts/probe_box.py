# -*- coding: utf-8 -*-
"""probe_box.py - 박스스코어/결장 정보/팀 수비 데이터 접근 점검 (읽기 전용, 기존 데이터는 건드리지 않음)"""
import json, os, re, sys, time, datetime
import requests

OUT = "probe"
os.makedirs(OUT, exist_ok=True)
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
     "Accept": "application/json,text/html,*/*"}
lines = []

def log(s=""):
    print(s)
    lines.append(str(s))

def get(url, **kw):
    try:
        r = requests.get(url, headers=H, timeout=25, **kw)
        return r
    except Exception as e:
        log("  요청 실패: %s %s" % (type(e).__name__, str(e)[:120]))
        return None

# 1) 최근 날짜 스코어보드에서 끝난 경기 찾기
log("== 1. ESPN 스코어보드 (최근 7일) ==")
events = []
today = datetime.datetime.utcnow().date()
for back in range(0, 8):
    d = today - datetime.timedelta(days=back)
    ds = d.strftime("%Y%m%d")
    url = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=" + ds
    r = get(url)
    if r is None:
        continue
    n = 0
    if r.status_code == 200:
        try:
            j = r.json()
            for ev in j.get("events", []):
                st = (ev.get("status", {}).get("type", {}) or {})
                events.append({"id": ev.get("id"), "name": ev.get("shortName"), "date": ds,
                               "completed": st.get("completed")})
                n += 1
        except Exception as e:
            log("  JSON 해석 실패 %s: %s" % (ds, e))
    log("  %s HTTP %s 경기 %d개" % (ds, r.status_code, n))
    time.sleep(0.5)
done = [e for e in events if e.get("completed")]
log("끝난 경기 합계: %d개 / 전체 %d개" % (len(done), len(events)))

# 2) 박스스코어 구조 확인
log("")
log("== 2. ESPN 박스스코어 (summary) ==")
sample_ok = False
for ev in done[:3]:
    url = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event=" + str(ev["id"])
    r = get(url)
    if r is None:
        continue
    log("%s %s HTTP %s 크기 %d" % (ev["date"], ev["name"], r.status_code, len(r.content)))
    if r.status_code != 200:
        continue
    try:
        j = r.json()
    except Exception as e:
        log("  JSON 해석 실패: %s" % e)
        continue
    log("  최상위 키: %s" % list(j.keys())[:20])
    bx = j.get("boxscore", {})
    log("  boxscore 키: %s" % list(bx.keys()))
    teams = bx.get("players", [])
    log("  팀 수: %d" % len(teams))
    for t in teams:
        tname = (t.get("team") or {}).get("displayName")
        for blk in t.get("statistics", []):
            labels = blk.get("labels") or blk.get("names")
            aths = blk.get("athletes", [])
            dnp = [a for a in aths if a.get("didNotPlay")]
            log("  [%s] 선수 %d명 / 결장(DNP 표시) %d명" % (tname, len(aths), len(dnp)))
            log("    표 항목: %s" % labels)
            if aths:
                a0 = aths[0]
                log("    첫 선수 키: %s" % list(a0.keys()))
                log("    첫 선수: %s %s" % ((a0.get("athlete") or {}).get("displayName"), a0.get("stats")))
            for a in dnp[:4]:
                log("    DNP 예: %s 사유=%s" % ((a.get("athlete") or {}).get("displayName"), a.get("reason")))
    # 로스터 표시 여부(전체 로스터와 비교하면 완전 결장 선수도 찾을 수 있음)
    for key in ("rosters", "injuries", "gameInfo", "header"):
        log("  '%s' 포함: %s" % (key, key in j))
    if "injuries" in j:
        log("  injuries 예시: %s" % json.dumps(j["injuries"], ensure_ascii=False)[:500])
    with open(os.path.join(OUT, "box_sample_%s.json" % ev["id"]), "w", encoding="utf-8") as f:
        json.dump(j, f, ensure_ascii=False)
    sample_ok = True
    break
if not sample_ok:
    log("박스스코어 샘플 확보 실패")

# 3) ESPN 팀 경기 일정 (팀별 경기/결장 판단용)
log("")
log("== 3. ESPN 팀 일정 (필라델피아 id=20) ==")
r = get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/20/schedule")
if r is not None:
    log("HTTP %s 크기 %d" % (r.status_code, len(r.content)))
    if r.status_code == 200:
        try:
            j = r.json()
            ev = j.get("events", [])
            log("  경기 %d개, 첫 키 %s" % (len(ev), list(ev[0].keys())[:12] if ev else None))
        except Exception as e:
            log("  JSON 해석 실패: %s" % e)

# 4) 대안: Basketball-Reference 박스스코어 (Inactive 목록 확인용)
log("")
log("== 4. Basketball-Reference 박스스코어 ==")
bbr_month = "https://www.basketball-reference.com/leagues/NBA_2027_games.html"
r = get(bbr_month)
bbr_link = None
if r is not None:
    r.encoding = "utf-8"
    log("일정 HTTP %s 크기 %d" % (r.status_code, len(r.text)))
    if r.status_code == 200:
        links = re.findall(r'href="(/boxscores/\d{8}0[A-Z]{3}\.html)"', r.text)
        log("  박스스코어 링크 %d개" % len(links))
        if links:
            bbr_link = "https://www.basketball-reference.com" + links[-1]
        else:
            m = re.findall(r'href="(/leagues/NBA_2027_games-[a-z]+\.html)"', r.text)
            log("  월별 일정 링크: %s" % m[:4])
            if m:
                time.sleep(3)
                r2 = get("https://www.basketball-reference.com" + m[-1])
                if r2 is not None and r2.status_code == 200:
                    links = re.findall(r'href="(/boxscores/\d{8}0[A-Z]{3}\.html)"', r2.text)
                    log("  (월별) 박스스코어 링크 %d개" % len(links))
                    if links:
                        bbr_link = "https://www.basketball-reference.com" + links[-1]
if bbr_link:
    time.sleep(4)
    log("샘플: " + bbr_link)
    r = get(bbr_link)
    if r is not None:
        r.encoding = "utf-8"
        t = r.text
        log("HTTP %s 크기 %d" % (r.status_code, len(t)))
        if r.status_code == 200:
            log("  box-XXX-game-basic 표 수: %d" % len(re.findall(r'id="box-[A-Z]{3}-game-basic"', t)))
            log("  'Inactive' 문구 포함: %s" % ("Inactive" in t))
            i = t.find("Inactive")
            if i >= 0:
                seg = re.sub(r"<[^>]+>", " ", t[i:i + 900])
                log("  Inactive 부분: " + re.sub(r"\s+", " ", seg)[:300])
            log("  Did Not Play 문구 포함: %s" % ("Did Not Play" in t))

# 5) 팀 수비(상대 허용) 지표
log("")
log("== 5. Basketball-Reference 팀 수비/상대 기록 ==")
time.sleep(4)
r = get("https://www.basketball-reference.com/leagues/NBA_2027.html")
if r is not None:
    r.encoding = "utf-8"
    t = r.text
    log("HTTP %s 크기 %d" % (r.status_code, len(t)))
    if r.status_code == 200:
        for tid in ("opponent-stats-per_game", "per_game-opponent", "advanced-team", "team-stats-per_game"):
            log("  표 id '%s' 포함: %s" % (tid, ('id="%s"' % tid) in t or (tid in t)))
        ids = sorted(set(re.findall(r'<table[^>]*id="([^"]+)"', t)))
        log("  페이지 표 id 목록: %s" % ids)

with open(os.path.join(OUT, "box_report.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
print("저장 완료: probe/box_report.txt")
