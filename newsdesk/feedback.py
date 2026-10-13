"""讀者回饋：收進來、淡化、變成下一期挑選時的傾向。

    options()      有哪些回饋選項（給介面照著畫按鈕，文案不要在兩邊各寫一份）
    items(day)     那天的簡報有哪幾則、各自的評分、哪幾則還沒回饋過
    record(payload) 收一包回饋（單則的選項或星等、整體的、自由文字、漏掉的、今天沒空看）
    signals()      給挑選用的傾向：避開什麼、想多看什麼、曾經漏掉什麼
    source_caps()  長期沒被喜歡的來源，少送一點標題給 AI
    report(days)   來源體檢與品質問題清單，給人看的

幾條刻意的設計：

- **回饋分軸，不是一個分數。** 「沒興趣」「不重要」「寫得不好」是三件不同的事；
  壓成一個 👎 的話，一篇「題材我最愛但摘要很爛」的負評會讓系統從此不再推那個題材。
  所以 craft（寫得不好）**完全不進選材**，只進品質報表。
- **淡化不是算權重，是「看不到就等於忘了」。** 超過時間窗的回饋不會出現在 prompt 裡，
  而且只取最近幾筆。正面的窗（60 天）比負面的（30 天）長：寧可多推一點，
  也不要因為幾次負評就讓一個題材永遠消失。
- **興趣檔（data/profile.md）才是主體。** 挑選是模型讀自然語言做的，所以這裡產生的
  是「給模型看的傾向」與「給人看的報表」，不是分數模型；要長期改變方向，
  是人去改興趣檔。這也是為什麼不需要訓練任何東西。
- **星等是輸入，軸才是效果（D14）。** 逐則的「喜歡／有用」各 1～5 顆星，存在
  daily_ratings（再打開時看得到）；同時換算成上面那幾個軸寫進 daily_feedback，
  所以挑選、降配額、報表只有一條路，不會因為多了星星就多一套規則。
- **「今天沒空看」不是回饋。** 它等於沒有回覆：不進選材、不進報表、不算回饋過，
  只記下來給之後看「哪幾天忙」。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from . import db

# 單則的回饋選項。label 是給介面用的文案（Telegram 按鈕、問答的選項）。
VOTES: dict[str, dict] = {
    "good":        {"axis": "like", "value": "good", "label": "👍 好"},
    "no-interest": {"axis": "topic", "value": "none", "label": "🚫 沒興趣"},
    "unimportant": {"axis": "importance", "value": "dull", "label": "🥱 不重要"},
    "bad-writing": {"axis": "craft", "value": "bad", "label": "✂️ 沒寫好"},
}
# 對整則簡報的評價。
OVERALL: dict[str, str] = {"good": "🔥 今天很好", "ok": "😐 普通", "bad": "🗑 今天很爛"}

# 「想多看」與「沒興趣」是對立的，記一個就要刪掉另一個；
# 「不重要」與「沒寫好」是各自獨立的，可以跟其他的並存
# （題材喜歡、但這件事不重要，是完全合理的組合）。
_OPPOSITE = {"like": "topic", "topic": "like"}

# 星等評分（D14）換算成軸的門檻。只有兩端有方向；3 顆星是「普通」，不留任何傾向。
#   喜歡 ≥4 → like（想多看）   喜歡 ≤2 → topic（沒興趣）   3 或沒給 → 兩個都拿掉
#   有用 ≤2 → importance（不夠重要）                       3–5 或沒給 → 拿掉
#   寫得不好 → craft（一樣只進品質報表）                    沒勾 → 拿掉
STARS = range(1, 6)
LIKE_UP, LIKE_DOWN, USEFUL_DOWN = 4, 2, 2

# 回饋能往回看多久（天）。正面的窗刻意比負面的長，見上面的設計說明。
WINDOW_DAYS = {"like": 60, "topic": 30, "importance": 30, "missed": 30}
# 送進 prompt 的筆數上限。給傾向就好，不是給規則。
PROMPT_LIMIT = {"like": 12, "topic": 12, "importance": 8, "missed": 6}
# 來源體檢的期間，以及「連這個都沒拿到 👍」要幾個負評才降級
SOURCE_REVIEW_DAYS = 28
SOURCE_DEMOTE_AT = 3


def options() -> dict:
    """介面要畫的選項。放在這裡，Telegram 那邊就不用自己維護一份文案。"""
    return {
        # 帶著 axis：介面要靠它把「這一則收到過什麼回饋」畫成圖示
        "vote_options": [{"vote": k, "axis": v["axis"], "label": v["label"]}
                         for k, v in VOTES.items()],
        "overall_options": [{"value": k, "label": v} for k, v in OVERALL.items()],
    }


def _cut(now: datetime, days: int) -> str:
    return db.tw_day(now - timedelta(days=days))


# ---------------------------------------------------------------------------
# 查
# ---------------------------------------------------------------------------

def _rating_view(row) -> dict:
    """daily_ratings 的一列 → 介面看到的 rating。"""
    return {"like": row["like_stars"], "useful": row["useful_stars"],
            "craft": bool(row["craft"]), "note": row["note"] or "", "at": row["rated_at"]}


def items(day: str, *, pending_only: bool = False) -> dict:
    """那天的簡報有哪幾則、各自已經收到什麼回饋。pending＝還沒回饋過的編號。

    每一則的 rating 是最後一次的星等評分（沒評過是 None）；feedback 是換算之後的軸
    （連同舊的單選按鈕），介面拿它畫圖示。skipped_at 是最後一次按「今天沒空看」的時間。
    """
    conn = db.get_conn()
    rows = conn.execute(
        "SELECT position, section, title FROM daily_positions WHERE day=? ORDER BY position",
        (day,)).fetchall()

    articles: dict[int, list[int]] = {}
    for r in conn.execute("SELECT position, article_id FROM daily_items WHERE day=?", (day,)):
        articles.setdefault(r["position"], []).append(r["article_id"])

    given: dict[int, list[dict]] = {}
    overall = None
    notes: list[str] = []
    for r in conn.execute(
            "SELECT position, axis, value, note FROM daily_feedback WHERE day=? ORDER BY id", (day,)):
        if r["axis"] == "overall":
            overall = r["value"]
        elif r["axis"] == "note" and r["position"] is None:
            notes.append(r["note"] or "")
        elif r["position"] is not None:
            given.setdefault(r["position"], []).append(
                {"axis": r["axis"], "value": r["value"], "note": r["note"] or ""})

    ratings = {r["position"]: _rating_view(r) for r in conn.execute(
        "SELECT position, like_stars, useful_stars, craft, note, rated_at "
        "FROM daily_ratings WHERE day=?", (day,))}

    out = []
    for r in rows:
        p = r["position"]
        # 評過星等就算回饋過了（介面上那一格變綠）。舊的單選按鈕則只有「這類好不好」
        # 算：單獨按「沒寫好」是品質問題，還沒表態喜不喜歡。
        done = p in ratings or any(f["axis"] in ("like", "topic") for f in given.get(p, []))
        if pending_only and done:
            continue
        out.append({"position": p, "section": r["section"], "title": r["title"],
                    "article_ids": articles.get(p, []), "feedback": given.get(p, []),
                    "rating": ratings.get(p), "answered": done})

    missed = [r["text"] for r in conn.execute(
        "SELECT text FROM daily_missed WHERE day=? ORDER BY id", (day,))]
    skip = conn.execute(
        "SELECT created_at FROM daily_skips WHERE day=? ORDER BY id DESC LIMIT 1", (day,)).fetchone()
    return {"ok": True, "day": day, "items": out,
            "pending": [i["position"] for i in out if not i["answered"]],
            "overall": overall, "notes": notes, "missed": missed,
            "skipped_at": skip["created_at"] if skip else None, **options()}


# ---------------------------------------------------------------------------
# 寫
# ---------------------------------------------------------------------------

def _save(conn, day: str, position: int | None, axis: str, value: str, note: str | None) -> None:
    if axis == "overall":       # 整體評價每天只留一個（position 是 NULL，唯一索引管不到）
        conn.execute("DELETE FROM daily_feedback WHERE day=? AND axis='overall'", (day,))
    opposite = _OPPOSITE.get(axis)
    if opposite and position is not None:
        conn.execute("DELETE FROM daily_feedback WHERE day=? AND position=? AND axis=?",
                     (day, position, opposite))
    conn.execute(
        "INSERT OR REPLACE INTO daily_feedback(day, position, axis, value, note, created_at) "
        "VALUES (?,?,?,?,?,?)", (day, position, axis, value, note or None, db.now_iso()))


def _keep(conn, day: str, position: int, axis: str, value: str) -> None:
    """這一則要有這個軸。已經是同一個值就不動它（重評同樣的分數不該改寫任何東西）。"""
    row = conn.execute("SELECT value FROM daily_feedback WHERE day=? AND position=? AND axis=?",
                       (day, position, axis)).fetchone()
    if row is None or row["value"] != value:
        _save(conn, day, position, axis, value, None)


def _drop(conn, day: str, position: int, *axes: str) -> None:
    conn.execute(
        f"DELETE FROM daily_feedback WHERE day=? AND position=? "
        f"AND axis IN ({','.join('?' * len(axes))})", (day, position, *axes))


def _apply_rating(conn, day: str, position: int, rating: dict) -> None:
    """星等換算成軸（門檻見 LIKE_UP 那幾行）。這一則的四個軸整組由這次評分決定：
    之前的評分或舊按鈕留下的，這次沒有對應的就拿掉——最後一次為準。"""
    like, useful = rating["like"], rating["useful"]
    if like is not None and like >= LIKE_UP:
        _keep(conn, day, position, "like", VOTES["good"]["value"])
        _drop(conn, day, position, "topic")
    elif like is not None and like <= LIKE_DOWN:
        _keep(conn, day, position, "topic", VOTES["no-interest"]["value"])
        _drop(conn, day, position, "like")
    else:
        _drop(conn, day, position, "like", "topic")
    if useful is not None and useful <= USEFUL_DOWN:
        _keep(conn, day, position, "importance", VOTES["unimportant"]["value"])
    else:
        _drop(conn, day, position, "importance")
    if rating["craft"]:
        _keep(conn, day, position, "craft", VOTES["bad-writing"]["value"])
    else:
        _drop(conn, day, position, "craft")


def _show(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _parse_rating(raw) -> dict:
    """檢查一筆星等評分，回傳整理過的版本；不合格丟 ValueError（訊息直接給使用者看）。

    星星只收 1～5 的整數或 null。0、6、"4"、true 一律拒絕，不替人猜意思。
    """
    if not isinstance(raw, dict):
        raise ValueError(f"ratings 的每一筆要是物件，收到 {_show(raw)}")
    item = raw.get("item")
    stars = {}
    for field in ("like", "useful"):
        v = raw.get(field)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v not in STARS):
            raise ValueError(f"第 {item} 則的 {field} 只能是 1～5 的整數或 null，收到 {_show(v)}")
        stars[field] = v
    craft = raw.get("craft")
    if craft is not None and not isinstance(craft, bool):
        raise ValueError(f"第 {item} 則的 craft 只能是 true／false，收到 {_show(craft)}")
    note = raw.get("note")
    if note is not None and not isinstance(note, str):
        raise ValueError(f"第 {item} 則的 note 要是文字，收到 {_show(note)}")
    rating = {"item": item, **stars, "craft": bool(craft), "note": (note or "").strip()}
    if rating["like"] is None and rating["useful"] is None and not rating["craft"] \
            and not rating["note"]:
        raise ValueError(f"第 {item} 則的評分是空的：喜歡、有用、寫得不好、留言至少要有一個")
    return rating


def record(payload: dict, *, now: datetime | None = None) -> dict:
    """收一包回饋。

    payload（全部欄位都可以省略，只給有的）：
        {"day": "2026-10-03",
         "votes": [{"item": 3, "vote": "good", "note": "這篇真的有用"}],
         "ratings": [{"item": 4, "like": 4, "useful": 2, "craft": false, "note": ""}],
         "overall": "ok",
         "note": "今天整體很糟",
         "missed": ["台積電法說會沒出現"],
         "skip": true}

    ratings 是星等評分（D14）：同一則再評一次就整筆換掉；like／useful 各是 1～5 或
    null，四個欄位至少要有一個（星星、craft=true、或留言）。同一包裡 votes 先寫、
    ratings 後寫，所以兩個都給同一則時以星等為準。skip＝今天沒空看，只記時間、
    不碰其他任何東西。

    回傳 {"ok", "day", "saved", "unknown", "pending", "items"}；unknown 是那天不存在的編號。
    """
    now = now or datetime.now(timezone.utc)
    day = str(payload.get("day") or "").strip() or db.tw_day(now)
    conn = db.get_conn()
    known = {r["position"] for r in conn.execute(
        "SELECT position FROM daily_positions WHERE day=?", (day,))}
    if not known:
        return {"ok": False, "day": day, "reason": f"{day} 沒有簡報紀錄，回饋對不到東西"}

    votes = payload.get("votes") or []
    overall = str(payload.get("overall") or "").strip()
    note = str(payload.get("note") or "").strip()
    missed = [str(m).strip() for m in (payload.get("missed") or []) if str(m).strip()]
    if overall and overall not in OVERALL:
        return {"ok": False, "day": day,
                "reason": f"overall 只能是 {'／'.join(OVERALL)}，收到 {overall}"}
    for v in votes:
        name = str(v.get("vote") or "").strip()
        if name not in VOTES:
            return {"ok": False, "day": day,
                    "reason": f"vote 只能是 {'／'.join(VOTES)}，收到 {name or '（空的）'}"}
    raw_ratings = payload.get("ratings") or []
    if not isinstance(raw_ratings, list):
        return {"ok": False, "day": day, "reason": f"ratings 要是陣列，收到 {_show(raw_ratings)}"}
    skip = payload.get("skip")
    if skip is not None and not isinstance(skip, bool):
        return {"ok": False, "day": day, "reason": f"skip 只能是 true／false，收到 {_show(skip)}"}
    try:
        ratings = [_parse_rating(r) for r in raw_ratings]
    except ValueError as e:
        return {"ok": False, "day": day, "reason": str(e)}

    saved, unknown = 0, []

    def position_of(item) -> int | None:
        """那天真的有這一則就回編號，沒有就記進 unknown。"""
        try:
            position = int(item)
        except (TypeError, ValueError):
            unknown.append(item)
            return None
        if position not in known:
            unknown.append(position)
            return None
        return position

    with db.tx() as c:
        for v in votes:
            position = position_of(v.get("item"))
            if position is None:
                continue
            spec = VOTES[str(v["vote"]).strip()]
            _save(c, day, position, spec["axis"], spec["value"], str(v.get("note") or "").strip())
            saved += 1
        for r in ratings:
            position = position_of(r["item"])
            if position is None:
                continue
            c.execute(
                "INSERT OR REPLACE INTO daily_ratings"
                "(day, position, like_stars, useful_stars, craft, note, rated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (day, position, r["like"], r["useful"], int(r["craft"]), r["note"] or None,
                 db.now_iso()))
            _apply_rating(c, day, position, r)
            saved += 1
        if skip:
            c.execute("INSERT INTO daily_skips(day, created_at) VALUES (?,?)",
                      (day, db.now_iso()))
            saved += 1
        if overall:
            _save(c, day, None, "overall", overall, None)
            saved += 1
        if note:
            c.execute(
                "INSERT INTO daily_feedback(day, position, axis, value, note, created_at) "
                "VALUES (?,NULL,'note','',?,?)", (day, note, db.now_iso()))
            saved += 1
        for m in missed:
            c.execute("INSERT INTO daily_missed(day, text, created_at) VALUES (?,?,?)",
                      (day, m, db.now_iso()))
            saved += 1

    result = items(day)
    return {"ok": True, "day": day, "saved": saved, "unknown": unknown,
            "pending": result["pending"], "items": result["items"]}


# ---------------------------------------------------------------------------
# 變成挑選時的傾向
# ---------------------------------------------------------------------------

def _titles(axis: str, now: datetime) -> list[str]:
    rows = db.get_conn().execute(
        """SELECT p.title FROM daily_feedback f
           JOIN daily_positions p ON p.day = f.day AND p.position = f.position
           WHERE f.axis = ? AND f.day >= ?
           ORDER BY f.day DESC, f.id DESC LIMIT ?""",
        (axis, _cut(now, WINDOW_DAYS[axis]), PROMPT_LIMIT[axis])).fetchall()
    return [r["title"] for r in rows]


def signals(now: datetime | None = None) -> dict:
    """給挑選用的傾向。空的就是還沒有回饋，prompt 裡那一段整個不會出現。

    craft（寫得不好）刻意不在這裡：那是產出品質的問題，不該改變選材。
    """
    now = now or datetime.now(timezone.utc)
    missed = [r["text"] for r in db.get_conn().execute(
        "SELECT text FROM daily_missed WHERE day >= ? ORDER BY id DESC LIMIT ?",
        (_cut(now, WINDOW_DAYS["missed"]), PROMPT_LIMIT["missed"]))]
    return {"liked": _titles("like", now), "avoid": _titles("topic", now),
            "dull": _titles("importance", now), "missed": missed}


def source_caps(base: int, now: datetime | None = None) -> dict[str, int]:
    """要降配額的來源 → 新的上限。

    判準刻意鈍：四週內一個 👍 都沒拿到、而且有三個以上「沒興趣／不重要」。
    降配額不是停用——來源完全消失就等於替使用者決定他不想看什麼。
    """
    now = now or datetime.now(timezone.utc)
    tally: dict[str, dict[str, int]] = {}
    for r in db.get_conn().execute(
            # 算「按了幾次」而不是「牽涉幾篇」：同一件大事有五家報導時，
            # 一個 🚫 不該讓那五個來源各記一筆負評。
            """SELECT a.source_key AS key, f.axis AS axis,
                      count(DISTINCT f.day || '#' || f.position) AS n
               FROM daily_feedback f
               JOIN daily_items i ON i.day = f.day AND i.position = f.position
               JOIN articles a ON a.id = i.article_id
               WHERE f.day >= ? GROUP BY key, axis""",
            (_cut(now, SOURCE_REVIEW_DAYS),)):
        tally.setdefault(r["key"], {})[r["axis"]] = r["n"]
    out = {}
    for key, counts in tally.items():
        negative = counts.get("topic", 0) + counts.get("importance", 0)
        if not counts.get("like") and negative >= SOURCE_DEMOTE_AT:
            out[key] = max(3, base // 3)
    return out


def unseen_sources(days: int = 14, now: datetime | None = None, limit: int = 12) -> list[str]:
    """最近都沒出現在簡報裡的來源，給「探索」那一則參考。

    探索的用途是刻意往外挑，所以它看的是「誰最近沒被選上」，
    不看任何回饋——不然連這個出口也會被負評收窄。
    """
    now = now or datetime.now(timezone.utc)
    rows = db.get_conn().execute(
        """SELECT s.name FROM sources s
           WHERE s.enabled = 1 AND s.key NOT IN (
               SELECT a.source_key FROM daily_items i JOIN articles a ON a.id = i.article_id
               WHERE i.day >= ?)
           ORDER BY s.sort_order LIMIT ?""",
        (_cut(now, days), limit)).fetchall()
    return [r["name"] for r in rows]


# ---------------------------------------------------------------------------
# 給人看的報表
# ---------------------------------------------------------------------------

def report(days: int = SOURCE_REVIEW_DAYS, now: datetime | None = None) -> dict:
    """來源體檢、品質問題、整體評價分佈、自由文字。決定要不要改興趣檔時看這個。"""
    now = now or datetime.now(timezone.utc)
    cut = _cut(now, days)
    conn = db.get_conn()

    sources: dict[str, dict] = {}
    for r in conn.execute(
            """SELECT a.source_key AS key, s.name AS name, count(*) AS sent
               FROM daily_items i JOIN articles a ON a.id = i.article_id
               JOIN sources s ON s.key = a.source_key
               WHERE i.day >= ? GROUP BY key""", (cut,)):
        sources[r["key"]] = {"source": r["key"], "name": r["name"], "sent": r["sent"],
                             "like": 0, "topic": 0, "importance": 0, "craft": 0}
    for r in conn.execute(
            """SELECT a.source_key AS key, f.axis AS axis, count(*) AS n
               FROM daily_feedback f
               JOIN daily_items i ON i.day = f.day AND i.position = f.position
               JOIN articles a ON a.id = i.article_id
               WHERE f.day >= ? GROUP BY key, axis""", (cut,)):
        if r["key"] in sources and r["axis"] in ("like", "topic", "importance", "craft"):
            sources[r["key"]][r["axis"]] = r["n"]

    # 星等評分換算出來的 craft 本身不帶留言，留言在評分那一筆，拿來當「哪裡寫得不好」
    craft = [{"day": r["day"], "position": r["position"], "title": r["title"], "note": r["note"]}
             for r in conn.execute(
                 """SELECT f.day, f.position, p.title,
                           COALESCE(NULLIF(f.note, ''), NULLIF(rt.note, '')) AS note
                    FROM daily_feedback f
                    JOIN daily_positions p ON p.day = f.day AND p.position = f.position
                    LEFT JOIN daily_ratings rt ON rt.day = f.day AND rt.position = f.position
                    WHERE f.axis='craft' AND f.day >= ? ORDER BY f.day DESC""", (cut,))]
    overall: dict[str, int] = {}
    for r in conn.execute(
            "SELECT value, count(*) n FROM daily_feedback WHERE axis='overall' AND day>=? "
            "GROUP BY value", (cut,)):
        overall[r["value"]] = r["n"]
    # 自由文字：整體的那幾則（axis='note'）、跟著某一則按鈕一起寫的、跟著星等評分寫的，
    # 都收進來。星星本身不在這裡——它們的效果已經換算成上面的軸算過了。
    notes = [{"day": r["day"], "position": r["position"], "text": r["note"]}
             for r in conn.execute(
                 """SELECT day, position, note FROM (
                        SELECT day, position, note, created_at AS at FROM daily_feedback
                        UNION ALL
                        SELECT day, position, note, rated_at AS at FROM daily_ratings)
                    WHERE note IS NOT NULL AND note <> '' AND day>=?
                    ORDER BY day DESC, at""", (cut,))]
    missed = [{"day": r["day"], "text": r["text"]} for r in conn.execute(
        "SELECT day, text FROM daily_missed WHERE day>=? ORDER BY day DESC", (cut,))]

    return {"ok": True, "days": days, "since": cut,
            "sources": sorted(sources.values(), key=lambda s: (-s["topic"] - s["importance"],
                                                               -s["sent"])),
            "demote": source_caps(20, now), "craft": craft, "overall": overall,
            "notes": notes, "missed": missed}
