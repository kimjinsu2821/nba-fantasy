"""추가 수집: 선수 사진, 뉴스, 요즘 뜨는 선수를 모아 docs/extra.json 에 저장합니다.
기존 collect.py 와 완전히 따로 돌아가므로, 여기서 실패해도 일정/부상/스탯 데이터에는 영향이 없습니다.
섹션별로 실패하면 이전에 저장해 둔 값을 그대로 유지합니다."""
import datetime
import email.utils
import json
import os
import re
import time
import unicodedata
import xml.etree.ElementTree as ET

import requests

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEAD = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
OUT = "docs/extra.json"
REPORT = "probe/collect_extra_report.txt"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
LOG = []


def log(msg):
    print(msg)
    LOG.append(str(msg))


def get(url, headers=None, tries=2, timeout=30):
    h = dict(HEAD)
    if headers:
        h.update(headers)
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=h, timeout=timeout)
            if r.status_code == 200:
                return r
            last = "HTTP %s" % r.status_code
        except Exception as e:
            last = "%s: %s" % (type(e).__name__, e)
        time.sleep(2)
    raise RuntimeError("%s -> %s" % (url, last))


def norm(s):
    """앱(index.html)의 norm() 과 같은 규칙으로 이름을 정리합니다."""
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = s.replace("đ", "d").replace("ł", "l").replace("ø", "o")
    s = re.sub(r"[.'’]", "", s)
    suf = {"jr", "sr", "ii", "iii", "iv", "v"}
    parts = [x for x in re.split(r"[^a-z0-9]+", s) if x and x not in suf]
    return " ".join(parts)


def strip_html(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------- 사진
def collect_photos():
    photos = {}
    espn_names = {}
    teams = get(ESPN + "/teams").json()["sports"][0]["leagues"][0]["teams"]
    for t in teams:
        tid = t["team"]["id"]
        try:
            j = get("%s/teams/%s/roster" % (ESPN, tid)).json()
        except Exception as e:
            log("  roster 실패 team=%s %s" % (tid, e))
            continue
        arr = []
        for a in j.get("athletes", []):
            if isinstance(a, dict) and "items" in a:
                arr.extend(a["items"])
            else:
                arr.append(a)
        for a in arr:
            name = a.get("fullName") or a.get("displayName")
            if not name:
                continue
            url = (a.get("headshot") or {}).get("href")
            if not url and a.get("id"):
                url = "https://a.espncdn.com/i/headshots/nba/players/full/%s.png" % a["id"]
            key = norm(name)
            if url:
                photos[key] = url
            if a.get("id"):
                espn_names[str(a["id"])] = key
        time.sleep(0.3)
    n_espn = len(photos)
    # Yahoo 부상 페이지의 사진으로 빈칸을 보충합니다.
    try:
        html = get("https://sports.yahoo.com/nba/injuries/").text
        for m in re.finditer(r'<img[^>]+src="([^"]+nba_cutout[^"]+)"[^>]*alt="([^"]+)"', html):
            key = norm(m.group(2))
            if key and key not in photos:
                photos[key] = m.group(1).replace("&amp;", "&").rstrip("\\")
    except Exception as e:
        log("  Yahoo 사진 보충 실패: %s" % e)
    log("사진: ESPN %d명, 보충 포함 %d명" % (n_espn, len(photos)))
    if n_espn < 100:
        raise RuntimeError("ESPN 사진이 너무 적음(%d)" % n_espn)
    return photos, espn_names


# ---------------------------------------------------------------- 뉴스
def to_iso(s):
    if not s:
        return ""
    try:
        d = email.utils.parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return ""
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def collect_news(known_keys, espn_names):
    items = []
    try:
        root = ET.fromstring(get("https://sports.yahoo.com/nba/rss.xml").content)
        for it in root.iter("item"):
            title = strip_html((it.findtext("title") or ""))
            link = (it.findtext("link") or "").strip()
            if title and link:
                items.append({"t": title, "l": link, "d": to_iso(it.findtext("pubDate")),
                              "s": "Yahoo Sports", "x": strip_html(it.findtext("description")), "p": []})
    except Exception as e:
        log("  Yahoo RSS 실패: %s" % e)
    try:
        j = get(ESPN + "/news?limit=50").json()
        for a in j.get("articles", []):
            link = ((a.get("links") or {}).get("web") or {}).get("href", "")
            title = strip_html(a.get("headline", ""))
            if not (title and link):
                continue
            ps = []
            for c in a.get("categories", []):
                if c.get("type") == "athlete" and c.get("athleteId") is not None:
                    k = espn_names.get(str(c["athleteId"]))
                    if k:
                        ps.append(k)
            items.append({"t": title, "l": link, "d": to_iso(a.get("published")),
                          "s": "ESPN", "x": strip_html(a.get("description", "")), "p": ps})
    except Exception as e:
        log("  ESPN 뉴스 실패: %s" % e)

    seen, uniq = set(), []
    for it in items:
        if it["l"] in seen:
            continue
        seen.add(it["l"])
        uniq.append(it)
    if not uniq:
        raise RuntimeError("뉴스를 한 건도 못 가져옴")

    last_map = {}
    for k in known_keys:
        parts = k.split()
        if len(parts) >= 2:
            last_map.setdefault(parts[-1], []).append(k)
    for it in uniq:
        full = " " + norm(it["t"] + " " + it["x"]) + " "
        title_only = " " + norm(it["t"]) + " "
        found = set(it["p"])
        for k in known_keys:
            if " " in k and (" " + k + " ") in full:
                found.add(k)
        for last, ks in last_map.items():
            if len(ks) == 1 and len(last) >= 4 and (" " + last + " ") in title_only:
                found.add(ks[0])
        it["p"] = sorted(found)
    uniq.sort(key=lambda x: x["d"], reverse=True)
    uniq = uniq[:60]
    for it in uniq:
        it["x"] = it["x"][:160]
    log("뉴스: %d건 (선수 연결된 기사 %d건)" % (len(uniq), sum(1 for i in uniq if i["p"])))
    return uniq


# ---------------------------------------------------------------- 요즘 뜨는 선수
def _hot_rows(j):
    rows = j.get("players", j) if isinstance(j, dict) else j
    out = []
    for e in rows or []:
        p = e.get("player", {}) if isinstance(e, dict) else {}
        o = p.get("ownership") or {}
        name = p.get("fullName")
        if not name:
            continue
        out.append({"key": norm(name), "name": name,
                    "owned": round(o.get("percentOwned", 0) or 0, 2),
                    "change": round(o.get("percentChange", 0) or 0, 2)})
    return out


def collect_hot():
    base = ("https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/%d/"
            "segments/0/leaguedefaults/3?view=kona_player_info")
    status_free = {"value": ["FREEAGENT", "WAIVERS"]}
    variants = [
        ("변화량순+무소속", {"players": {"filterStatus": status_free, "limit": 100,
                                    "sortPercentChange": {"sortPriority": 1, "sortAsc": False}}}),
        ("변화량순", {"players": {"limit": 100,
                               "sortPercentChange": {"sortPriority": 1, "sortAsc": False}}}),
        ("보유율순", {"players": {"limit": 300,
                              "sortPercOwned": {"sortPriority": 1, "sortAsc": False}}}),
        ("보유율순+무소속", {"players": {"filterStatus": status_free, "limit": 300,
                                    "sortPercOwned": {"sortPriority": 1, "sortAsc": False}}}),
    ]
    for season in (2027, 2026):
        for label, flt in variants:
            url = base % season
            try:
                r = requests.get(url, timeout=30, headers=dict(HEAD, **{
                    "x-fantasy-filter": json.dumps(flt)}))
            except Exception as e:
                log("인기 시도 %d/%s: 접속 실패 %s" % (season, label, e))
                continue
            if r.status_code != 200:
                log("인기 시도 %d/%s: HTTP %s %s" % (season, label, r.status_code,
                                                  (r.text or "")[:150].replace("\n", " ")))
                continue
            try:
                out = _hot_rows(r.json())
            except Exception as e:
                log("인기 시도 %d/%s: 해석 실패 %s" % (season, label, e))
                continue
            up = [x for x in out if x["change"] > 0]
            up.sort(key=lambda x: x["change"], reverse=True)
            log("인기 시도 %d/%s: 받은 선수 %d명, 보유율 상승 %d명" % (season, label, len(out), len(up)))
            if up:
                log("인기: 시즌 %d, 방식 %s, %d명 채택" % (season, label, min(20, len(up))))
                return up[:20]
    raise RuntimeError("모든 방식 실패(위 '인기 시도' 줄 참고)")


# ---------------------------------------------------------------- 실행
def main():
    old = load_json(OUT) or {}
    data = load_json("docs/data.json") or {}
    known = set(p.get("key") for p in data.get("players", []) if p.get("key"))
    status = {}
    res = {}

    try:
        res["photos"], espn_names = collect_photos()
        status["photos"] = "ok"
    except Exception as e:
        log("사진 실패: %s" % e)
        res["photos"], espn_names = old.get("photos", {}), {}
        status["photos"] = "이전값 유지: %s" % e
    known |= set(res["photos"].keys())

    try:
        res["news"] = collect_news(known, espn_names)
        status["news"] = "ok"
    except Exception as e:
        log("뉴스 실패: %s" % e)
        res["news"] = old.get("news", [])
        status["news"] = "이전값 유지: %s" % e

    try:
        res["hot"] = collect_hot()
        status["hot"] = "ok"
    except Exception as e:
        log("인기 실패: %s" % e)
        res["hot"] = old.get("hot", [])
        status["hot"] = "이전값 유지: %s" % e

    now = datetime.datetime.now(datetime.timezone.utc)
    res["generated_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    res["status"] = status
    os.makedirs("docs", exist_ok=True)
    os.makedirs("probe", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    log("상태: %s" % json.dumps(status, ensure_ascii=False))
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))


if __name__ == "__main__":
    main()
