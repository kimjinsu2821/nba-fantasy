# -*- coding: utf-8 -*-
"""collect_prev.py - 작년(2025-26 시즌) 선수 평균 기록 수집
Basketball-Reference 시즌 경기당 기록표 1장을 받아 docs/prev.json 으로 저장한다.
- 요청은 1번뿐이라 사이트에 부담이 거의 없다.
- 받기에 실패하면 기존 docs/prev.json 을 그대로 두고, 실패 사실을 data/prev_report.txt 에 적는다.
- 기존 data.json / players_all.json 등은 건드리지 않는다.
"""
import json, os, re, sys, time, unicodedata, datetime
from html import unescape
import requests

END_YEAR = os.environ.get("PREV_END_YEAR", "2026")      # 2025-26 시즌은 2026
LABEL = "%d-%02d" % (int(END_YEAR) - 1, int(END_YEAR) % 100)
URL = "https://www.basketball-reference.com/leagues/NBA_%s_per_game.html" % END_YEAR
OUT = "docs/prev.json"
REPORT = "data/prev_report.txt"
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
     "Accept": "text/html,application/xhtml+xml"}
lines = []

def log(s=""):
    print(s)
    lines.append(str(s))

def norm(s):
    """앱(index.html)의 norm() 과 같은 규칙: 악센트 제거, 소문자, 접미사(jr, sr, ii...) 제거"""
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = s.replace("đ", "d").replace("ł", "l").replace("ø", "o")
    s = re.sub(r"[.'’]", "", s)
    suf = {"jr", "sr", "ii", "iii", "iv", "v"}
    return " ".join(x for x in re.split(r"[^a-z0-9]+", s) if x and x not in suf)

def fetch_html():
    for i in range(4):
        try:
            r = requests.get(URL, headers=H, timeout=40)
            log("  HTTP %s (시도 %d)" % (r.status_code, i + 1))
            if r.status_code == 200:
                return r.text
            if r.status_code in (403, 429, 500, 502, 503, 504):
                time.sleep(10 + 15 * i)
                continue
            return None
        except Exception as e:
            log("  요청 오류: %s" % type(e).__name__)
            time.sleep(8 + 8 * i)
    return None

def cells(tr):
    d = {}
    for m in re.finditer(r'<t[dh][^>]*?data-stat="([^"]+)"[^>]*>(.*?)</t[dh]>', tr, re.S):
        txt = unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        d[m.group(1)] = txt
    return d

def fl(x):
    try:
        return float(x)
    except Exception:
        return None

def parse(html):
    # 표가 주석 안에 들어 있는 경우도 처리
    if "per_game_stats" not in html:
        return {}
    m = re.search(r'<table[^>]*id="per_game_stats".*?</table>', html, re.S)
    if not m:
        html2 = html.replace("<!--", "").replace("-->", "")
        m = re.search(r'<table[^>]*id="per_game_stats".*?</table>', html2, re.S)
    if not m:
        return {}
    rows = {}
    for tr in re.findall(r"<tr[^>]*>.*?</tr>", m.group(0), re.S):
        if 'class="thead"' in tr[:80]:
            continue
        c = cells(tr)
        name = c.get("name_display") or c.get("player")
        if not name or name == "Player":
            continue
        rows.setdefault(name, []).append(c)
    out = {}
    for name, lst in rows.items():
        c = lst[0]                          # 여러 팀을 거친 선수는 첫 줄이 시즌 합계(TOT)
        g, mp = fl(c.get("games") or c.get("g")), fl(c.get("mp_per_g"))
        if not g or not mp:
            continue
        fgp, ftp = fl(c.get("fg_pct")), fl(c.get("ft_pct"))
        team = c.get("team_name_abbr") or c.get("team_id") or ""
        if len(lst) > 1:
            team = lst[-1].get("team_name_abbr") or lst[-1].get("team_id") or team
        rec = {
            "n": name, "tm": team, "g": int(g), "min": mp,
            "pts": fl(c.get("pts_per_g")), "reb": fl(c.get("trb_per_g")), "ast": fl(c.get("ast_per_g")),
            "stl": fl(c.get("stl_per_g")), "blk": fl(c.get("blk_per_g")), "tpm": fl(c.get("fg3_per_g")),
            "tov": fl(c.get("tov_per_g")),
            "fga": fl(c.get("fga_per_g")), "fg_pct": None if fgp is None else round(fgp * 100, 1),
            "fta": fl(c.get("fta_per_g")), "ft_pct": None if ftp is None else round(ftp * 100, 1),
        }
        out[norm(name)] = rec
    return out

def main():
    log("작년(%s) 기록 수집 시작 %s" % (LABEL, datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")))
    log("주소: " + URL)
    html = fetch_html()
    players = parse(html) if html else {}
    log("읽은 선수 수: %d" % len(players))
    ok = len(players) >= 200
    if ok:
        os.makedirs("docs", exist_ok=True)
        data = {"season": LABEL, "updated": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "source": "Basketball-Reference", "players": players}
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        log("저장 완료: %s (%d명, %.0fKB)" % (OUT, len(players), os.path.getsize(OUT) / 1024))
        for nm in ("nikola jokic", "stephen curry", "victor wembanyama", "luka doncic"):
            r = players.get(nm)
            if r:
                log("  확인 %s: %d경기 %.1f분 %.1f점 %.1f리바 %.1f어시" % (r["n"], r["g"], r["min"], r["pts"] or 0, r["reb"] or 0, r["ast"] or 0))
            else:
                log("  확인 %s: 없음" % nm)
    else:
        log("선수가 200명 미만이라 저장하지 않았습니다. 기존 prev.json 이 있으면 그대로 둡니다.")
        log("원인 후보: 사이트가 자동 접속을 막았거나(403/429), 표 형식이 바뀌었습니다.")
    os.makedirs("data", exist_ok=True)
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    if not ok:
        sys.exit(1)

if __name__ == "__main__":
    main()
