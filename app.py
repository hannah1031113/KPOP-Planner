"""K-POP Planner: one-file Streamlit prototype.

Merge of the team's budget, crawler/CSV and checkbox modules.
Run: streamlit run app.py
"""
from __future__ import annotations

import calendar
import re
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup

# -----------------------------------------------------------------------------
# Shared configuration and schema
# -----------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "kpop_planner.db"
CSV_PATH = ROOT / "activities.csv"
DEMO_PATH = ROOT / "sample_activities.csv"
HOME_URL = "https://www.tickettw.com/"
KMONSTAR_JSON_URL = "https://www.kmonstar.com.tw/collections/allalbum/products.json?limit=250"
COLUMNS = [
    "event_id", "group", "activity_name", "date", "type", "price",
    "venue", "source_url", "updated_at",
]
KPOP_GROUPS = [
    "TWICE", "BTS", "IVE", "SEVENTEEN", "BLACKPINK", "AESPA",
    "NEWJEANS", "LE SSERAFIM", "STRAY KIDS", "BABYMONSTER",
    "MAMAMOO", "BIGBANG", "T.O.P", "BOYNEXTDOOR", "NCT", "EXO",
    "ENHYPEN", "TXT", "(G)I-DLE", "ITZY", "NMIXX", "RIIZE",
    "ZEROBASEONE", "SUPER JUNIOR", "SHINee", "TAEYEON", "IU",
    "JISOO", "WENDY",
]


def add_months_safe(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def add_years_safe(day: date, years: int) -> date:
    return date(day.year + years, day.month,
                min(day.day, calendar.monthrange(day.year + years, day.month)[1]))


def is_within_two_years(value: str, today: date | None = None) -> bool:
    base = today or date.today()
    try:
        day = datetime.strptime(value, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return False
    return base <= day <= add_years_safe(base, 2)


# -----------------------------------------------------------------------------
# Web crawler & SQLite / CSV export (integrated from member's original approach)
# Web collection is user-initiated; results depend on the source site's structure.
# -----------------------------------------------------------------------------
def init_db() -> None:
    con = sqlite3.connect(DB_PATH)
    try:
        con.execute('''
            CREATE TABLE IF NOT EXISTS kpop_items (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                "group" TEXT NOT NULL,
                activity_name TEXT NOT NULL,
                "date" TEXT NOT NULL,
                type TEXT NOT NULL,
                price INTEGER NOT NULL DEFAULT 0,
                venue TEXT DEFAULT '',
                source_url TEXT DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE("group", type, activity_name, "date")
            )
        ''')
        con.commit()
    finally:
        con.close()


def fetch_page_soup(url: str, timeout: int = 10, retries: int = 1) -> BeautifulSoup | None:
    """Fetch a public page, with bounded retry and no site restriction bypass."""
    headers = {"User-Agent": "KPOPPlanner-StudentProject/1.0 (+educational demo)"}
    for attempt in range(retries + 1):
        try:
            response = requests.get(url, headers=headers, timeout=timeout)
            response.raise_for_status()
            return BeautifulSoup(response.content, "html.parser")
        except requests.RequestException:
            if attempt < retries:
                time.sleep(1)
    return None


def match_kpop_group(text: str) -> str | None:
    text_upper = str(text).upper()
    # Longer names first to reduce accidental substring collisions.
    for group in sorted(KPOP_GROUPS, key=len, reverse=True):
        regex = r"(?<![A-Z0-9])" + re.escape(group.upper()) + r"(?![A-Z0-9])"
        if re.search(regex, text_upper):
            return "TOP" if group == "T.O.P" else group.upper()
    return None


def get_kpop_detail_urls() -> list[dict]:
    soup = fetch_page_soup(HOME_URL)
    if soup is None:
        return []
    targets, seen = [], set()
    for a in soup.find_all("a", href=True):
        url = urljoin(HOME_URL, a["href"].strip())
        if not re.search(r"/concert-ticket/\d+/?$", url) or url in seen:
            continue
        seen.add(url)
        title = " ".join(a.get_text(" ", strip=True).split())
        group = match_kpop_group(title)
        if group:
            targets.append({"group": group, "url": url})
    return targets


def parse_tickettw_detail(
    soup: BeautifulSoup, url: str, fallback_group: str = "",
    base_date: date | None = None,
) -> dict | None:
    """Parse fields seen in the team's source PDF; unrecognized pages are skipped."""
    today = base_date or date.today()
    lines = [line.strip() for line in soup.get_text("\n", strip=True).splitlines() if line.strip()]
    summary = lines[:90]
    title_node = soup.find("h1") or soup.title
    name = title_node.get_text(" ", strip=True).split("｜")[0].strip() if title_node else ""
    group = match_kpop_group(name) or fallback_group
    if not name or not group:
        return None
    event_type = "見面會" if any(x in name.upper() for x in ("見面會", "FANMEETING", "FAN MEETING")) else "演唱會"

    fields = {"演出日期": "", "門票價錢": "", "演出場館": ""}
    for i, line in enumerate(summary[:-1]):
        for label in fields:
            if line.startswith(label) and not fields[label]:
                fields[label] = summary[i + 1]
    full_text = "\n".join(summary)
    match = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})日?", fields["演出日期"] or full_text)
    if not match:
        return None
    try:
        event_date = date(*(int(match.group(i)) for i in (1, 2, 3)))
    except ValueError:
        return None
    date_str = event_date.strftime("%Y-%m-%d")
    if not is_within_two_years(date_str, today):
        return None

    raw_price = fields["門票價錢"]
    price_values = []
    if not any(x in raw_price for x in ("待公布", "待公佈", "尚未公布", "尚未公佈", "未定")):
        for number in re.findall(r"\b(\d{1,2},?\d{3}|\d{3})\b", raw_price):
            value = int(number.replace(",", ""))
            if 500 <= value <= 30000:
                price_values.append(value)
    # In the source PDF a missing price is 0; the UI explicitly calls it unknown.
    price = min(price_values) if price_values else 0
    return {
        "group": group, "activity_name": name[:120], "date": date_str,
        "type": event_type, "price": price, "venue": fields["演出場館"][:60],
        "source_url": url, "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def extract_album_date(product: dict, title: str, fallback: date) -> str:
    """Original source uses collection date if a release date is unidentifiable."""
    content = f"{title} {product.get('brief') or ''}"
    match = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})日?", content)
    if match:
        try:
            return date(*(int(match.group(i)) for i in (1, 2, 3))).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return fallback.strftime("%Y-%m-%d")


def scrape_kmonstar_albums_json(base_date: date | None = None) -> list[dict]:
    today = base_date or date.today()
    try:
        r = requests.get(KMONSTAR_JSON_URL, timeout=10,
                         headers={"User-Agent": "KPOPPlanner-StudentProject/1.0"})
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError):
        return []
    products = data.get("products", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    records = []
    for product in products:
        if not isinstance(product, dict):
            continue
        name = str(product.get("title", "")).strip()
        if not name or any(x in name for x in ("[應募]", "簽名會", "合照活動", "LUCKY DRAW", "線下簽售", "一日店長")):
            continue
        group = match_kpop_group(name)
        if group is None:
            continue
        raw_price = product.get("price")
        variants = product.get("variants")
        if raw_price in (None, "") and isinstance(variants, list) and variants:
            raw_price = variants[0].get("price")
        try:
            price = int(float(raw_price))
        except (ValueError, TypeError):
            continue
        if not (200 <= price <= 10000):
            continue
        raw_url = str(product.get("url") or "").strip()
        records.append({
            "group": group, "activity_name": name[:120],
            "date": extract_album_date(product, name, today),
            "type": "專輯", "price": price, "venue": "",
            "source_url": urljoin("https://www.kmonstar.com.tw", raw_url) if raw_url else KMONSTAR_JSON_URL,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
    return records


def upsert_items(records: list[dict]) -> int:
    if not records:
        return 0
    init_db()
    sql = '''
        INSERT INTO kpop_items ("group", activity_name, "date", type, price, venue, source_url, updated_at)
        VALUES (:group, :activity_name, :date, :type, :price, :venue, :source_url, :updated_at)
        ON CONFLICT("group", type, activity_name, "date") DO UPDATE SET
            price = excluded.price, venue = excluded.venue,
            source_url = excluded.source_url, updated_at = excluded.updated_at
    '''
    con = sqlite3.connect(DB_PATH)
    try:
        con.executemany(sql, records)
        con.commit()
    finally:
        con.close()
    return len(records)


def export_activities_csv() -> pd.DataFrame:
    """Export *all fields* needed by the display, not just 6 original CSV columns."""
    init_db()
    con = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query('''
            SELECT event_id, "group", activity_name, "date", type,
                   price, venue, source_url, updated_at
            FROM kpop_items ORDER BY "date", event_id
        ''', con)
    finally:
        con.close()
    df.to_csv(CSV_PATH, index=False, encoding="utf-8-sig")
    return df


def run_scrape_and_save() -> dict:
    """Manual refresh: keep existing data if a source temporarily fails."""
    init_db()
    today = date.today()
    targets = get_kpop_detail_urls()
    concerts = []
    for target in targets:
        soup = fetch_page_soup(target["url"])
        if soup is not None:
            item = parse_tickettw_detail(soup, target["url"], target["group"], today)
            if item:
                concerts.append(item)
        time.sleep(0.3)
    albums = scrape_kmonstar_albums_json(today)
    number = upsert_items(concerts + albums)
    # Avoid overwriting a previously prepared CSV if both sources fail today.
    if number == 0 and CSV_PATH.exists():
        previous = read_events(CSV_PATH)
        return {"new_or_updated": 0, "total_in_csv": len(previous),
                "concerts_found": 0, "albums_found": 0}
    df = export_activities_csv()
    return {"new_or_updated": number, "total_in_csv": len(df),
            "concerts_found": len(concerts), "albums_found": len(albums)}


# -----------------------------------------------------------------------------
# Data import and budget logic
# -----------------------------------------------------------------------------
def read_events(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    try:
        df = pd.read_csv(path, dtype={"event_id": str}, encoding="utf-8-sig")
    except (OSError, ValueError, pd.errors.EmptyDataError, pd.errors.ParserError):
        return pd.DataFrame(columns=COLUMNS)
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = "" if col != "price" else 0
    df = df[COLUMNS].copy()
    df["price"] = pd.to_numeric(df["price"], errors="coerce").fillna(0).clip(lower=0)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    for col in ("group", "activity_name", "type", "venue", "source_url"):
        df[col] = df[col].fillna("").astype(str)
    df["event_id"] = df["event_id"].astype(str)
    df = df.drop_duplicates(subset=["event_id"], keep="last")
    return df.reset_index(drop=True)


def total_of_selected(selected: pd.DataFrame) -> tuple[int, int]:
    """Return sum of known prices and number of unknown-price items."""
    if selected.empty:
        return 0, 0
    price = selected["price"]
    unknown = int((price <= 0).sum())
    return int(price[price > 0].sum()), unknown


def money(amount: int) -> str:
    return f"NT$ {amount:,}"


def sync_checkbox(item_id: str) -> None:
    """Callback executes before rerun, keeping the summary immediately in sync."""
    key = f"checked_{item_id}"
    selected_ids = st.session_state.selected_ids
    if st.session_state.get(key, False):
        selected_ids.add(item_id)
    else:
        selected_ids.discard(item_id)


def calendar_view(confirmed: list[dict]) -> None:
    """Basic calendar preview; teammate may replace with full calendar module."""
    st.subheader("個人行事曆")
    concerts = [e for e in confirmed if e.get("type") in ("演唱會", "見面會")]
    if not concerts:
        st.info("目前沒有已加入行事曆的演唱會或見面會。")
        return
    monthly = {}
    for item in concerts:
        day = pd.to_datetime(item["date"], errors="coerce")
        if pd.isna(day):
            continue
        key = (day.year, day.month, day.day)
        monthly.setdefault(key, []).append(item)
    months = sorted({(y, m) for y, m, _ in monthly})
    if not months:
        st.info("尚無有效活動日期。")
        return
    opts = [f"{y} 年 {m} 月" for y, m in months]
    selected_month = st.selectbox("選擇月份", range(len(months)), format_func=lambda i: opts[i])
    year, month = months[selected_month]
    headings = st.columns(7)
    for col, label in zip(headings, ("一", "二", "三", "四", "五", "六", "日")):
        col.markdown(f"**週{label}**")
    for week in calendar.monthcalendar(year, month):
        for col, number in zip(st.columns(7), week):
            if number:
                lines = [f"**{number}**"]
                for entry in monthly.get((year, month, number), []):
                    lines.append(f"🎵 {entry['group']} {entry['activity_name']}")
                col.markdown("  \n".join(lines))
    st.caption("此為基本月曆預覽，可由負責行事曆的組員進一步擴充。")


# -----------------------------------------------------------------------------
# Main Streamlit page
# -----------------------------------------------------------------------------
def main() -> None:
    st.set_page_config(page_title="K-POP Planner", page_icon="🎵", layout="wide")
    if "selected_ids" not in st.session_state:
        st.session_state.selected_ids = set()
    if "confirmed_events" not in st.session_state:
        st.session_state.confirmed_events = []
    if "search" not in st.session_state:
        st.session_state.search = {"group": "TWICE", "types": ["演唱會", "見面會"]}
    if "calendar_visible" not in st.session_state:
        st.session_state.calendar_visible = False

    left, right = st.columns([1, 2.4], gap="large")
    with left:
        st.header("Search Settings")
        budget = st.number_input("預算上限（NT$）", min_value=0, value=15000, step=500, key="budget")
        name = st.text_input("團體名稱", value="TWICE", key="group_query")
        st.write("活動類型")
        concert = st.checkbox("演唱會", value=True, key="type_concert")
        meeting = st.checkbox("見面會", value=True, key="type_meeting")
        album = st.checkbox("專輯", value=False, key="type_album")
        if st.button("搜尋活動", use_container_width=True, type="primary"):
            st.session_state.search = {
                "group": name.strip(),
                "types": [kind for kind, yes in (("演唱會", concert), ("見面會", meeting), ("專輯", album)) if yes],
            }
            st.session_state.calendar_visible = False

        st.divider()
        use_demo = st.checkbox("使用示範資料（測試模式）", value=not CSV_PATH.exists(), key="use_demo")
        if st.button("更新網路活動資料", use_container_width=True):
            with st.spinner("正在向公開資料來源取得資訊…"):
                try:
                    summary = run_scrape_and_save()
                    if summary["new_or_updated"]:
                        st.success(f"更新完成：處理 {summary['new_or_updated']} 筆資料。取消勾選示範模式即可查看。")
                    else:
                        st.warning("本次沒有取得新資料；可能是來源沒有新活動或網站格式已改變。")
                except (OSError, sqlite3.Error, requests.RequestException, ValueError) as exc:
                    st.error(f"更新失敗：{exc}")
        st.caption("爬蟲可能受來源資料與網站結構影響；不保證包含全部活動。")

    source = DEMO_PATH if use_demo else CSV_PATH
    events = read_events(source)
    source_name = "DEMO" if use_demo else "CSV"
    if st.session_state.get("last_source") != source_name:
        st.session_state.selected_ids = set()
        st.session_state.confirmed_events = []
        st.session_state.last_source = source_name
    events["uid"] = source_name + ":" + events["event_id"].astype(str)
    valid_ids = set(events["uid"])
    st.session_state.selected_ids.intersection_update(valid_ids)
    selected = events[events["uid"].isin(st.session_state.selected_ids)].copy()
    total, unknown_count = total_of_selected(selected)
    left_amount = int(budget) - total

    with right:
        st.title("K-POP Planner")
        st.caption("韓團活動資訊整合與預算規劃系統")
        if use_demo:
            st.warning("目前是測試模式：所有活動均為虛構示範資料，並非實際演唱會公告。")
        elif events.empty:
            st.warning("目前沒有讀到 activities.csv。請點左側『更新網路活動資料』或開啟示範模式。")
        if st.session_state.calendar_visible:
            if st.button("← 返回活動列表"):
                st.session_state.calendar_visible = False
                st.rerun()
            calendar_view(st.session_state.confirmed_events)
            return

        a, b, c = st.columns(3)
        a.metric("已選活動", f"{len(selected)} 項")
        b.metric("可計算總花費", money(total))
        c.metric("剩餘預算", money(left_amount))
        if selected.empty:
            st.info("請先勾選想參加的活動。")
        elif left_amount < 0:
            st.error(f"總花費已超出預算！超出 {money(-left_amount)}。")
        elif unknown_count:
            st.warning(f"目前已知金額未超支，但有 {unknown_count} 項未公布價格，無法確認計畫可行。")
        else:
            st.success(f"計畫可行！剩餘預算 {money(left_amount)}。")
        if unknown_count and left_amount < 0:
            st.warning(f"另有 {unknown_count} 項價格未公布，實際費用可能更高。")

        st.divider()
        params = st.session_state.search
        group_query = params["group"]
        filtered = events.copy()
        if group_query:
            filtered = filtered[filtered["group"].str.contains(group_query, case=False, na=False, regex=False)]
        filtered = filtered[filtered["type"].isin(params["types"])]
        # User's original plan: only the next six months, not the crawler's entire two years.
        now = date.today()
        last_day = add_months_safe(now, 6)
        filtered = filtered[(filtered["date"].dt.date >= now) & (filtered["date"].dt.date <= last_day)]
        filtered = filtered.sort_values(["date", "group", "activity_name"])
        st.subheader(f"{group_query or '全部韓團'}｜未來半年活動")
        st.caption(f"查詢範圍：{now:%Y-%m-%d} 至 {last_day:%Y-%m-%d}｜搜尋到 {len(filtered)} 項")
        if filtered.empty:
            st.info("沒有符合目前搜尋條件的活動；可以更換團體或勾選其他活動類型。")
        else:
            h1, h2, h3, h4 = st.columns([3, 1.2, 1.6, 1.2])
            h1.write("**活動（勾選）**")
            h2.write("**日期**")
            h3.write("**地點**")
            h4.write("**票價**")
            for _, item in filtered.iterrows():
                event_id = item["uid"]
                date_str = item["date"].strftime("%Y-%m-%d")
                price = int(item["price"])
                row1, row2, row3, row4 = st.columns([3, 1.2, 1.6, 1.2])
                with row1:
                    st.checkbox(
                        f"{item['group']}｜{item['activity_name']}（{item['type']}）",
                        value=event_id in st.session_state.selected_ids,
                        key=f"checked_{event_id}",
                        on_change=sync_checkbox,
                        args=(event_id,),
                    )
                row2.write(date_str)
                row3.write(item["venue"] or "—")
                row4.write(f"{money(price)} 起" if price > 0 and item["type"] in ("演唱會", "見面會") else (money(price) if price > 0 else "尚未公布"))
                if item["source_url"]:
                    st.caption(f"公告來源：{item['source_url']}")
        st.caption("演出票價以資料來源的最低公開票價估算；若未公布票價，暫不計入總額。專輯日期可能為資料蒐集日期，請以來源公告為準。")
        st.divider()
        if st.button("將選取的活動加入行事曆", type="primary", use_container_width=True):
            selected_now = events[events["uid"].isin(st.session_state.selected_ids)]
            st.session_state.confirmed_events = selected_now.to_dict("records")
            if selected_now.empty:
                st.warning("請先選擇活動。")
            else:
                st.session_state.calendar_visible = True
                st.rerun()
        if st.session_state.confirmed_events and st.button("查看個人行事曆"):
            st.session_state.calendar_visible = True
            st.rerun()


if __name__ == "__main__":
    main()
