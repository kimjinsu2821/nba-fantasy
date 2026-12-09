"""사진, 뉴스, 인기 순위를 가져올 수 있는 곳이 있는지 점검합니다. (화면에는 영향 없음)"""
import re, json, os, traceback
import requests

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
OUT = []


def log(s):
    OUT.append(str(s))
    print(s, flush=True)


def get(url, headers=None):
    h = dict(UA)
    if headers:
        h.update(headers)
    r = requests.get(url, headers=h, timeout=30)
    r.encoding = "utf-8"
    return r


def section(name, fn):
    log("\n===== %s =====" % name)
    try:
        fn()
    except Exception:
        log("오류: " + traceback.format_exc()[-400:])


def a_yahoo_photo():
    r = get("https://sports.yahoo.com/nba/players/6014/")
    log("HTTP %s, 길이 %d" % (r.status_code, len(r.text)))
    t = r.text
    for m in re.findall(r'<meta[^>]+property="og:image"[^>]*>', t)[:2]:
        log("og:image: " + m[:300])
    imgs = re.findall(r'https://[^"\' )]+(?:\.png|\.jpg|\.jpeg|\.webp)[^"\' )]*', t)
    hs = [u for u in imgs if re.search(r'head|player|nba', u, re.I)]
    log("headshot 비슷한 이미지 주소 %d개" % len(hs))
    for u in hs[:6]:
        log("  " + u[:220])


def b_yahoo_news():
    for url in ["https://sports.yahoo.com/nba/players/6014/news/",
                "https://sports.yahoo.com/nba/injuries/"]:
        r = get(url)
        log("%s -> HTTP %s, 길이 %d" % (url, r.status_code, len(r.text)))
        links = re.findall(r'href="([^"]*(?:/news/|/article/|/nba/[a-z0-9-]+-\d{6,}\.html)[^"]*)"', r.text)
        uniq = []
        for l in links:
            if l not in uniq:
                uniq.append(l)
        log("  뉴스처럼 보이는 링크 %d개" % len(uniq))
        for l in uniq[:8]:
            log("    " + l[:200])
    for url in ["https://sports.yahoo.com/nba/rss.xml", "https://sports.yahoo.com/nba/rss/"]:
        r = get(url)
        log("%s -> HTTP %s, 길이 %d" % (url, r.status_code, len(r.text)))
        if r.status_code == 200:
            for t in re.findall(r"<title>(.*?)</title>", r.text, re.S)[:4]:
                log("    제목: " + t.strip()[:120])
            break


def c_espn_roster_photo():
    r = get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/dal/roster")
    log("HTTP %s" % r.status_code)
    d = r.json()
    ath = d.get("athletes", [])
    log("선수 %d명" % len(ath))
    for a in ath[:3]:
        log("  %s | id=%s | headshot=%s" % (a.get("fullName"), a.get("id"), (a.get("headshot") or {}).get("href")))
    if ath:
        u = (ath[0].get("headshot") or {}).get("href")
        if u:
            ir = get(u)
            log("사진 파일 접속: HTTP %s, %s, %d바이트" % (ir.status_code, ir.headers.get("content-type"), len(ir.content)))


def d_espn_news():
    r = get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/news?limit=10")
    log("HTTP %s" % r.status_code)
    d = r.json()
    arts = d.get("articles", [])
    log("기사 %d개" % len(arts))
    for a in arts[:4]:
        log("  %s | %s | %s" % (a.get("published"), (a.get("headline") or "")[:80], ((a.get("links") or {}).get("web") or {}).get("href")))
        cats = [c.get("description") for c in a.get("categories", []) if c.get("type") == "athlete"]
        log("    관련 선수: %s" % cats[:3])


def e_espn_fantasy():
    flt = {"players": {"limit": 15, "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
                       "filterStatsForTopScoringPeriodIds": {"value": 5, "additionalValue": []}}}
    for yr in (2027, 2026):
        url = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/%d/segments/0/leaguedefaults/3?view=kona_player_info" % yr
        r = get(url, {"X-Fantasy-Filter": json.dumps(flt)})
        log("시즌 %d: HTTP %s, 길이 %d" % (yr, r.status_code, len(r.text)))
        if r.status_code == 200:
            try:
                d = r.json()
            except Exception:
                log("  JSON 아님: " + r.text[:200])
                continue
            pl = d.get("players", d if isinstance(d, list) else [])
            log("  선수 %d명" % len(pl))
            for p in pl[:5]:
                pp = p.get("player", {})
                o = pp.get("ownership", {})
                log("   %s | 보유율 %s | 변화 %s | 추가율변화 %s" % (pp.get("fullName"), o.get("percentOwned"), o.get("percentChange"), o.get("percentStarted")))
            break


def f_yahoo_trend():
    for url in ["https://basketball.fantasysports.yahoo.com/nba/players",
                "https://sports.yahoo.com/nba/players/",
                "https://sports.yahoo.com/fantasy/basketball/"]:
        r = get(url)
        t = r.text
        log("%s -> HTTP %s, 길이 %d, 'Trending' 포함=%s, 'Add' 포함=%s" % (url, r.status_code, len(t), "rending" in t, "% Rostered" in t or "Rostered" in t))


section("A. Yahoo 선수 페이지 사진", a_yahoo_photo)
section("B. Yahoo 뉴스 링크 / RSS", b_yahoo_news)
section("C. ESPN 로스터 사진", c_espn_roster_photo)
section("D. ESPN 뉴스", d_espn_news)
section("E. ESPN 판타지 보유율(인기 순위)", e_espn_fantasy)
section("F. Yahoo 인기 선수/Trending", f_yahoo_trend)

os.makedirs("probe", exist_ok=True)
with open("probe/extra_report.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(OUT))
