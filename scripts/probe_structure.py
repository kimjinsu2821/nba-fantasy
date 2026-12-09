"""Yahoo 구조 확인용 스크립트. 데이터 가공 없이, 데이터가 어디에 어떤 이름으로 있는지만 짧게 출력합니다."""
import os, re, json, time, datetime, requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

TARGETS = {
    "injuries": "https://sports.yahoo.com/nba/injuries/",
    "stats":    "https://sports.yahoo.com/nba/stats/",
    "schedule": "https://sports.yahoo.com/nba/schedule/?date=2026-12-09",
    "player":   "https://sports.yahoo.com/nba/players/6014/",
    "gamelog":  "https://sports.yahoo.com/nba/players/6014/gamelog/",
}

NEEDLES = ["Dončić", "Doncic", "Wembanyama"]
KEYWORDS = ["Dončić", "Doncic", "Wembanyama", "Injury", "injury", "gamesPlayed", "points"]


def short(s, n=100):
    return re.sub(r"\s+", " ", str(s))[:n]


def strip_tags(s):
    return short(re.sub(r"<[^>]+>", " ", s), 40)


def keys_of(obj, n=15):
    if isinstance(obj, dict):
        return list(obj.keys())[:n]
    if isinstance(obj, list):
        return "list[%d]" % len(obj)
    return type(obj).__name__


def find_paths(obj, path="", out=None, limit=3, depth=0):
    if out is None:
        out = []
    if len(out) >= limit or depth > 40:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            find_paths(v, path + "." + str(k), out, limit, depth + 1)
            if len(out) >= limit:
                break
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:2000]):
            find_paths(v, path + "[%d]" % i, out, limit, depth + 1)
            if len(out) >= limit:
                break
    elif isinstance(obj, str):
        if any(n in obj for n in NEEDLES):
            out.append(short(path, 150) + " = " + short(obj, 50))
    return out


def analyze(name, url):
    L = []
    L.append("=" * 8 + " " + name + " " + "=" * 8)
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
    except Exception as e:
        L.append("접속 실패: %s: %s" % (type(e).__name__, e))
        return L
    html = r.text
    L.append("상태 %s, 최종주소 %s, %d자" % (r.status_code, r.url, len(html)))
    t = re.search(r"<title[^>]*>(.*?)</title>", html, re.S)
    L.append("제목: " + (short(t.group(1), 80) if t else "없음"))

    # 1) 표(table)
    tables = re.findall(r"<table.*?</table>", html, re.S)
    L.append("표(table) 개수: %d" % len(tables))
    for i, tb in enumerate(tables[:2]):
        ths = [strip_tags(x) for x in re.findall(r"<th[^>]*>(.*?)</th>", tb, re.S)][:12]
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S)
        first = []
        for row in rows:
            cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
            if cells:
                first = [strip_tags(c) for c in cells][:10]
                break
        L.append("  표%d 머리글: %s" % (i + 1, ths))
        L.append("  표%d 첫 행: %s (행 %d개)" % (i + 1, first, len(rows)))

    # 2) JSON 덩어리
    blobs = []
    for m in re.finditer(r"<script([^>]*)>(.*?)</script>", html, re.S):
        attrs, body = m.group(1), m.group(2)
        if "json" in attrs.lower() or "__NEXT_DATA__" in attrs:
            blobs.append((short(attrs, 70), body))
    m = re.search(r"root\.App\.main\s*=\s*(\{.*?\});\s*\n", html, re.S)
    if m:
        blobs.append(("root.App.main", m.group(1)))
    L.append("JSON 덩어리 개수: %d" % len(blobs))
    for attrs, body in sorted(blobs, key=lambda x: -len(x[1]))[:4]:
        try:
            data = json.loads(body)
            L.append("  [%s] %d자, 최상위: %s" % (attrs, len(body), keys_of(data)))
            for p in find_paths(data):
                L.append("    선수이름 위치: " + p)
        except Exception:
            L.append("  [%s] %d자, JSON 해석 실패, 앞부분: %s" % (attrs, len(body), short(body, 80)))

    # 3) 키워드
    for k in KEYWORDS:
        c = html.count(k)
        if c:
            i = html.find(k)
            L.append("키워드 %s: %d회, 예: ...%s..." % (k, c, short(html[max(0, i - 60):i + 60], 120)))
    return L


all_lines = ["점검 시각(UTC): " + datetime.datetime.now(datetime.timezone.utc).isoformat(), ""]
for name, url in TARGETS.items():
    all_lines += analyze(name, url)
    time.sleep(2)

os.makedirs("probe", exist_ok=True)
with open("probe/structure.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(all_lines))
print("\n".join(all_lines))
