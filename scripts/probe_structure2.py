"""Yahoo 2차 구조 점검. 데이터 가공 없이 구조만 짧게 출력합니다."""
import os, re, json, time, datetime, requests

H = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}
B = "https://sports.yahoo.com"


def get(url):
    return requests.get(url, headers=H, timeout=30)


def short(s, n=100):
    return re.sub(r"\s+", " ", str(s))[:n]


def clean(s):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", " ", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def unesc(s):
    return s.replace('\\"', '"')


def overview(L, name, url):
    try:
        r = get(url)
    except Exception as e:
        L.append("[%s] 접속 실패: %s: %s" % (name, type(e).__name__, e))
        return None
    html = r.text
    ids = set(re.findall(r"/nba/players/(\d+)", html))
    tabs = re.findall(r"<table.*?</table>", html, re.S)
    L.append("[%s] 상태 %s, %d자, 선수번호 %d종, 표 %d개, role=row %d개" % (
        name, r.status_code, len(html), len(ids), len(tabs), html.count('role="row"')))
    for i, tb in enumerate(tabs[:6]):
        ths = [clean(x)[:20] for x in re.findall(r"<th[^>]*>(.*?)</th>", tb, re.S)][:12]
        L.append("   표%d 머리글 %s, 줄 %d" % (i + 1, ths, len(re.findall(r"<tr", tb))))
    return html


def sec_injuries(L):
    L.append("##### A. injuries: 팀 이름 위치와 선수 줄 구조")
    html = get(B + "/nba/injuries/").text
    shown = 0
    total = 0
    for m in re.finditer(r"<table", html):
        end = html.find("</table>", m.start())
        tb = html[m.start():end]
        if "Status" not in tb:
            continue
        total += 1
        if shown < 5:
            before = clean(html[max(0, m.start() - 3000):m.start()])[-90:]
            rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S)
            L.append("  부상표 %d: 바로 앞 글자 '...%s', 줄 %d개" % (total, before, len(rows)))
            if shown < 2 and len(rows) > 1:
                L.append("    첫 선수줄 원본: " + short(rows[1], 700))
            shown += 1
    L.append("  부상표 총 %d개" % total)
    i = html.find('\\"lastName\\":\\"Wembanyama')
    if i >= 0:
        L.append("  Wembanyama JSON 주변: " + short(unesc(html[max(0, i - 500):i + 700]), 1000))


def sec_stats(L):
    L.append("##### B. 전체 선수 목록 찾기")
    html = overview(L, "stats", B + "/nba/stats/")
    if html:
        for n, m in enumerate(re.finditer(r"/nba/players/10094", html)):
            if n >= 4:
                break
            L.append("  웸반야마 링크 %d번째 주변 글자: %s" % (
                n + 1, clean(html[max(0, m.start() - 300):m.start() + 2500])[:250]))
    for name, path in [("stats_t1", "/nba/stats/?selectedTable=1"),
                       ("stats_p2", "/nba/stats/?page=2"),
                       ("players", "/nba/players/")]:
        overview(L, name, B + path)
        time.sleep(2)
    th = get(B + "/nba/teams/").text
    slugs = sorted(set(re.findall(r"/nba/teams/([a-z0-9\-]+)/", th)))
    L.append("  팀 주소 이름 %d개: %s" % (len(slugs), slugs[:40]))
    slug = "la-lakers" if "la-lakers" in slugs else (slugs[0] if slugs else None)
    if slug:
        overview(L, "roster:" + slug, B + "/nba/teams/%s/roster/" % slug)


def sec_gamelog(L):
    L.append("##### C. 경기별 기록 위치")
    for name, path in [("gamelog", "/nba/players/6014/gamelog/"), ("player", "/nba/players/6014/")]:
        html = get(B + path).text
        L.append("[%s] 'OKC' %d회, '117-113' %d회, 'nba.g.' %d회" % (
            name, html.count("OKC"), html.count("117-113"), html.count("nba.g.")))
        i = html.find("nba.g.")
        if i >= 0:
            L.append("  nba.g. 주변: " + short(unesc(html[max(0, i - 300):i + 500]), 700))
        scripts = re.findall(r"<script([^>]*)>(.*?)</script>", html, re.S)
        for attrs, body in sorted(scripts, key=lambda x: -len(x[1]))[:5]:
            L.append("  스크립트 %d자 속성[%s] 앞부분: %s" % (len(body), short(attrs, 50), short(body, 90)))
        time.sleep(2)


def sec_schedule(L):
    L.append("##### D. schedule: 시간 정보")
    html = get(B + "/nba/schedule/?date=2026-12-09").text
    m = re.search(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S)
    if m:
        data = json.loads(m.group(1))
        items = data.get("itemListElement", [])
        L.append("  ld+json 항목 %d개" % len(items))
        if items:
            L.append("  첫 항목: " + short(json.dumps(items[0], ensure_ascii=False), 700))
    tb = re.search(r"<table.*?</table>", html, re.S)
    if tb:
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tb.group(0), re.S)
        for r in rows[1:4]:
            cells = [clean(c)[:40] for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            L.append("  표 줄: %s" % cells)
        if len(rows) > 1:
            L.append("  첫 줄 원본: " + short(rows[1], 700))


OTHERS = [
    ("BBR 평균표", "https://www.basketball-reference.com/leagues/NBA_2027_per_game.html"),
    ("BBR 돈치치 경기별", "https://www.basketball-reference.com/players/d/doncilu01/gamelog/2027"),
    ("NBA 공식 오늘경기", "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json"),
    ("ESPN 부상", "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"),
    ("ESPN 경기", "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"),
]


def sec_other(L):
    L.append("##### E. 다른 출처가 열리는지")
    for name, url in OTHERS:
        try:
            r = get(url)
            line = "[%s] 상태 %s, %d자" % (name, r.status_code, len(r.text))
            try:
                data = r.json()
                line += ", JSON 최상위: %s" % (list(data.keys())[:10] if isinstance(data, dict) else "list")
            except Exception:
                line += ", 표 %d개, 'Luka' 포함=%s" % (r.text.count("<table"), "Luka" in r.text)
            L.append(line)
        except Exception as e:
            L.append("[%s] 실패: %s: %s" % (name, type(e).__name__, e))
        time.sleep(4)


L = ["점검 시각(UTC): " + datetime.datetime.now(datetime.timezone.utc).isoformat(), ""]
for fn in (sec_injuries, sec_stats, sec_gamelog, sec_schedule, sec_other):
    try:
        fn(L)
    except Exception as e:
        L.append("  구간 실패 %s: %s" % (type(e).__name__, e))
    L.append("")

os.makedirs("probe", exist_ok=True)
with open("probe/structure2.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(L))
print("\n".join(L))
