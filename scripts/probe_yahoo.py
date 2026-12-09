"""Yahoo Sports 점검용 스크립트.
GitHub 서버에서 Yahoo 페이지가 실제로 열리는지, 어떤 형태로 오는지만 기록합니다.
결과는 probe/ 폴더에 저장됩니다. 데이터 가공은 하지 않습니다."""
import os, re, time, datetime, requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

TARGETS = {
    "injuries":   "https://sports.yahoo.com/nba/injuries/",
    "stats":      "https://sports.yahoo.com/nba/stats/",
    "schedule":   "https://sports.yahoo.com/nba/schedule/",
    "schedule_d": "https://sports.yahoo.com/nba/schedule/?date=2026-12-09",
    "player":     "https://sports.yahoo.com/nba/players/6014/",
    "gamelog":    "https://sports.yahoo.com/nba/players/6014/gamelog/",
    "players":    "https://sports.yahoo.com/nba/players/",
    "teams":      "https://sports.yahoo.com/nba/teams/",
    "fantasy":    "https://sports.yahoo.com/nba/stats/?selectedTable=0",
}

os.makedirs("probe", exist_ok=True)
lines = ["점검 시각(UTC): " + datetime.datetime.utcnow().isoformat(), ""]

for name, url in TARGETS.items():
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        html = r.text
        with open(f"probe/{name}.html", "w", encoding="utf-8") as f:
            f.write(html)
        has_json = bool(re.search(r"root\.App\.main|__NEXT_DATA__|application/json", html))
        lines.append(f"{name}: HTTP {r.status_code}, {len(html)}자, 내장 JSON 흔적={has_json}, 'Don' 포함={'Don' in html}")
    except Exception as e:
        lines.append(f"{name}: 실패 - {type(e).__name__}: {e}")
    time.sleep(2)

with open("probe/report.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
print("\n".join(lines))
