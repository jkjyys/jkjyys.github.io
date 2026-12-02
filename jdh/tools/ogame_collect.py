#!/usr/bin/env python3
"""OGame 공개 통계(로그인 없이 읽는 서버 API)를 받아 현황판용 JSON으로 저장한다.
서버: Xolotlan (EN 279). 순위는 게임 쪽에서 1시간마다, 플레이어와 동맹 목록은 하루마다 갱신된다.
표준 라이브러리만 쓴다. 실패하면 기존 파일을 그대로 두고 오류만 남긴다."""
import json, os, sys, time, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone

BASE = "https://s279-en.ogame.gameforge.com/api"
ALLY_TAG = "JDH"
OURS = ["Lord Beid", "lulth", "sh3039", "Genesis"]   # 동맹 명단이 비어 있을 때의 예비 목록
NEAR_SYSTEMS = 15                                     # 우리 행성 기준 같은 은하 앞뒤 몇 태양계까지 근처로 볼지
NEAR_LIMIT = 25
HIST_DAYS = 30
TYPES = {0: "total", 1: "economy", 2: "research", 3: "military", 4: "milLost", 5: "milBuilt", 6: "milDestroyed", 7: "honor"}
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data")

def get(path, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(f"{BASE}/{path}", headers={"User-Agent": "jdh-dashboard-stats/1.0 (public statistics reader)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return ET.fromstring(r.read())
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"{path}: {last}")

def iso(ts):
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).isoformat()
    except Exception:  # noqa: BLE001
        return None

def coords(s):
    try:
        g, sy, p = (int(x) for x in s.split(":"))
        return g, sy, p
    except Exception:  # noqa: BLE001
        return None

def main():
    os.makedirs(OUT, exist_ok=True)
    now = datetime.now(timezone.utc)
    server = get("serverData.xml")
    sd = {c.tag: (c.text or "").strip() for c in server}
    players_x = get("players.xml")
    allys_x = get("alliances.xml")
    uni_x = get("universe.xml")
    players = {p.get("id"): {"id": p.get("id"), "name": p.get("name"), "status": p.get("status") or "", "ally": p.get("alliance") or ""} for p in players_x}
    allys = {a.get("id"): {"id": a.get("id"), "name": a.get("name"), "tag": a.get("tag"), "members": [m.get("id") for m in a.findall("player")]} for a in allys_x}
    hs, stamps = {}, {}
    for t, key in TYPES.items():
        try:
            x = get(f"highscore.xml?category=1&type={t}")
        except RuntimeError as e:
            print("warn", e, file=sys.stderr)
            continue
        stamps[key] = iso(x.get("timestamp"))
        for p in x:
            d = hs.setdefault(p.get("id"), {})
            d[key] = {"rank": int(p.get("position")), "score": int(float(p.get("score")))}
            if p.get("ships") is not None:
                d.setdefault("ships", int(p.get("ships")))
    ax = get("highscore.xml?category=2&type=0")
    ally_rank = {a.get("id"): {"rank": int(a.get("position")), "score": int(float(a.get("score")))} for a in ax}
    planets = {}
    for pl in uni_x:
        c = coords(pl.get("coords") or "")
        if not c:
            continue
        planets.setdefault(pl.get("player"), []).append({"coords": pl.get("coords"), "name": pl.get("name"), "moon": pl.find("moon") is not None, "c": c})

    ally = next((a for a in allys.values() if (a["tag"] or "").upper() == ALLY_TAG), None)
    our_ids = list(ally["members"]) if ally and ally["members"] else []
    if not our_ids:
        our_ids = [pid for pid, p in players.items() if p["name"] in OURS]
    our_set = set(our_ids)

    def card(pid):
        p = players.get(pid, {"id": pid, "name": "?", "status": "", "ally": ""})
        a = allys.get(p["ally"]) if p.get("ally") else None
        return {"id": pid, "name": p["name"], "status": p["status"], "ally": a["tag"] if a else "",
                "hs": hs.get(pid, {}), "planets": [{k: v for k, v in q.items() if k != "c"} for q in planets.get(pid, [])]}

    accounts = sorted((card(pid) for pid in our_ids), key=lambda c: c["hs"].get("total", {}).get("rank", 10**9))
    ours_xy = [q["c"] for pid in our_ids for q in planets.get(pid, [])]
    near = []
    for pid, pls in planets.items():
        if pid in our_set or pid not in players:
            continue
        best = None
        for q in pls:
            for o in ours_xy:
                if q["c"][0] != o[0]:
                    continue
                d = abs(q["c"][1] - o[1])
                if d <= NEAR_SYSTEMS and (best is None or d < best[0]):
                    best = (d, q["coords"], f"{o[0]}:{o[1]}:{o[2]}")
        if best:
            c = card(pid)
            c.pop("planets")
            c.update({"dist": best[0], "at": best[1], "to": best[2]})
            near.append(c)
    near.sort(key=lambda c: (-(c["hs"].get("military", {}).get("score", 0)), c["dist"]))
    near = near[:NEAR_LIMIT]
    top = []
    for pid, d in sorted(hs.items(), key=lambda kv: kv[1].get("total", {}).get("rank", 10**9))[:10]:
        c = card(pid)
        c.pop("planets")
        top.append(c)
    ally_out = None
    if ally:
        ally_out = {"id": ally["id"], "tag": ally["tag"], "name": ally["name"], "members": len(ally["members"]), **ally_rank.get(ally["id"], {})}
    data = {"fetched": now.isoformat(), "source": BASE, "server": {k: sd.get(k) for k in ("name", "number", "language", "speed", "speedFleetPeaceful", "speedFleetWar", "galaxies", "systems", "debrisFactor", "version") if k in sd},
            "stamps": stamps, "players": len(players), "alliances": len(allys), "ally": ally_out, "accounts": accounts, "near": near, "top": top,
            "allyTop": [{"tag": allys.get(i, {}).get("tag", "?"), "name": allys.get(i, {}).get("name", "?"), **r} for i, r in sorted(ally_rank.items(), key=lambda kv: kv[1]["rank"])[:10]]}
    with open(os.path.join(OUT, "ogame.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    # 시간별 기록: 순위 갱신 시각이 바뀐 때만 한 줄 추가
    hp = os.path.join(OUT, "ogame_history.json")
    try:
        hist = json.load(open(hp, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        hist = []
    st = stamps.get("total")
    if st and (not hist or hist[-1].get("t") != st):
        row = {"t": st, "a": {c["name"]: [c["hs"].get("total", {}).get("score"), c["hs"].get("total", {}).get("rank"), c["hs"].get("military", {}).get("score"), c["hs"].get("military", {}).get("rank")] for c in accounts}}
        if ally_out:
            row["ally"] = [ally_out.get("score"), ally_out.get("rank")]
        hist.append(row)
        cut = now.timestamp() - HIST_DAYS * 86400
        hist = [h for h in hist if datetime.fromisoformat(h["t"]).timestamp() >= cut]
        with open(hp, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, separators=(",", ":"))
    print(f"ok accounts={len(accounts)} near={len(near)} hist={len(hist)} stamp={st}")

if __name__ == "__main__":
    main()
