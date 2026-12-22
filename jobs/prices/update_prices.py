"""Fetch NEPSE prices, store them, link Telegram chats and send price alerts."""

import asyncio
import json
import os
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html import escape
from zoneinfo import ZoneInfo

import boto3
import psycopg
from psycopg.rows import dict_row
from nepseman_api import NepseClient

NEPAL = ZoneInfo("Asia/Kathmandu")
FETCH_TIMEOUT_SECONDS = 90
RETRY_DELAY_SECONDS = 20
REARM = Decimal("0.01")  # an alert re-arms once the price moves 1% back out

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
FROM_EMAIL = os.environ.get("ALERT_FROM_EMAIL", "")
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1")

# Colors for each kind of message: good news, bad news, a heads-up.
TONES = {
    "good": {"color": "#1e7a4c", "icon": "\U0001F7E2"},  # green circle
    "bad": {"color": "#b3261e", "icon": "\U0001F534"},   # red circle
    "info": {"color": "#3b3f8f", "icon": "\U0001F535"},  # blue circle
}

SYMBOLS_SQL = """
    select symbol from public.stocks
    union select distinct symbol from public.snapshot_holdings
    union select distinct symbol from public.plans
"""

PREVIOUS_SQL = """
    select symbol, ltp, day_high, day_low, trade_date, source
      from public.market_prices where symbol = any(%s)
"""

# NEPSE prices replace manual and CSV prices; among NEPSE prices, only newer ones win.
UPSERT_SQL = """
    insert into public.market_prices
      (symbol, ltp, previous_close, price_time, source, updated_at, day_high, day_low, trade_date)
    values (%s, %s, %s, %s, 'nepse', now(), %s, %s, %s)
    on conflict (symbol) do update
       set ltp = excluded.ltp,
           previous_close = excluded.previous_close,
           price_time = excluded.price_time,
           source = excluded.source,
           updated_at = now(),
           day_high = excluded.day_high,
           day_low = excluded.day_low,
           trade_date = excluded.trade_date
     where market_prices.source <> 'nepse'
        or market_prices.price_time < excluded.price_time
"""

HISTORY_SQL = """
    insert into public.price_history (symbol, trade_date, close) values (%s, %s, %s)
    on conflict (symbol, trade_date) do update set close = excluded.close
"""

PLANS_SQL = """
    select p.id, p.user_id, p.symbol, p.direction, p.low, p.high, p.stop, p.near_pct, p.note,
           p.zone_fired, p.near_fired, p.stop_fired,
           u.email,
           coalesce(n.alert_emails, '{}') as alert_emails,
           coalesce(n.email_on, true) as email_on,
           coalesce(n.telegram_on, true) as telegram_on,
           t.chat_id
      from public.plans p
      join auth.users u on u.id = p.user_id
      left join public.notify_settings n on n.user_id = p.user_id
      left join public.telegram_links t on t.user_id = p.user_id
     where p.mode = 'alert' and p.symbol = any(%s)
"""


def log(message: str) -> None:
    print(f"{datetime.now(NEPAL):%Y-%m-%d %H:%M:%S} {message}", flush=True)


def to_price(value) -> Decimal | None:
    if value is None:
        return None
    try:
        price = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return price if price > 0 else None


def to_time(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=NEPAL)


def to_date(value) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return datetime.now(NEPAL).date()


def money(value: Decimal) -> str:
    return f"{value:,.2f}"


def signed_pct(value: Decimal | None) -> str:
    if value is None:
        return "—"
    return f"{'+' if value >= 0 else '−'}{abs(value):.2f}%"


def connect(url: str) -> psycopg.Connection:
    return psycopg.connect(url, connect_timeout=15, prepare_threshold=None, row_factory=dict_row)


# ---------------------------------------------------------------- Messages

@dataclass
class Message:
    """One alert, written once and rendered for Telegram, plain-text email and HTML email."""
    kind: str        # near, zone or stop
    tone: str        # good, bad or info
    title: str       # "UPPER reached your sell target"
    rows: list       # [("Price", "312.40"), ...]
    footer: str = ""

    def telegram(self) -> str:
        lines = [f"{TONES[self.tone]['icon']} <b>{escape(self.title)}</b>", ""]
        lines += [f"{escape(label)}: <b>{escape(value)}</b>" for label, value in self.rows]
        if self.footer:
            lines += ["", f"<i>{escape(self.footer)}</i>"]
        return "\n".join(lines)

    def text(self) -> str:
        width = max(len(label) for label, _ in self.rows)
        lines = [self.title, ""] + [f"{label.ljust(width)}  {value}" for label, value in self.rows]
        if self.footer:
            lines += ["", self.footer]
        return "\n".join(lines)

    def html(self) -> str:
        color = TONES[self.tone]["color"]
        rows = "".join(
            f'<tr><td style="padding:8px 24px 8px 0;color:#62627a;font-size:15px">{escape(label)}</td>'
            f'<td style="padding:8px 0;font-size:17px;font-weight:600;color:#22223a">{escape(value)}</td></tr>'
            for label, value in self.rows
        )
        footer = (
            f'<p style="margin:20px 0 0;font-size:14px;color:#62627a">{escape(self.footer)}</p>' if self.footer else ""
        )
        return (
            '<div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:520px;margin:0 auto;padding:24px">'
            f'<div style="border-left:5px solid {color};padding:4px 0 4px 16px;margin-bottom:16px">'
            f'<div style="font-size:21px;font-weight:700;color:#22223a;line-height:1.3">{escape(self.title)}</div></div>'
            f'<table style="border-collapse:collapse">{rows}</table>{footer}'
            '<p style="margin:28px 0 0;font-size:12px;color:#9a9ab0">NEPSE tracker alerts. '
            "Change or turn off alerts in the tracker, under Plans and Settings.</p></div>"
        )


# ---------------------------------------------------------------- Telegram

def telegram(method: str, **params) -> dict:
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/{method}"
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(url, data, timeout=15) as response:
        return json.load(response)


def send_telegram(chat_id: int, text: str, html: bool = False) -> bool:
    try:
        params = {"chat_id": chat_id, "text": text}
        if html:
            params["parse_mode"] = "HTML"
        return bool(telegram("sendMessage", **params).get("ok"))
    except Exception as error:
        log(f"Telegram send failed: {error!r}")
        return False


def link_telegram_chats(url: str) -> None:
    """Match '/start <code>' messages to codes made in the app, then acknowledge them."""
    if not TELEGRAM_TOKEN:
        return
    updates = telegram("getUpdates", timeout=0).get("result", [])
    if not updates:
        return

    with connect(url) as conn, conn.transaction():
        for update in updates:
            message = update.get("message") or {}
            text = (message.get("text") or "").strip()
            chat_id = (message.get("chat") or {}).get("id")
            if not chat_id or not text.startswith("/start"):
                continue

            parts = text.split(maxsplit=1)
            code = parts[1].strip() if len(parts) > 1 else ""
            row = None
            if code:
                row = conn.execute(
                    "select user_id from public.notify_settings"
                    " where telegram_code = %s and telegram_code_expires > now()",
                    (code,),
                ).fetchone()

            if row:
                conn.execute(
                    "insert into public.telegram_links (user_id, chat_id) values (%s, %s)"
                    " on conflict (user_id) do update set chat_id = excluded.chat_id, linked_at = now()",
                    (row["user_id"], chat_id),
                )
                conn.execute(
                    "update public.notify_settings set telegram_code = null, telegram_code_expires = null"
                    " where user_id = %s",
                    (row["user_id"],),
                )
                send_telegram(chat_id, "Connected. Your NEPSE price alerts will arrive here.")
                log("Linked a Telegram chat")
            else:
                send_telegram(
                    chat_id,
                    "To connect, open Settings in the NEPSE tracker and press Connect Telegram.",
                )

    # Acknowledge everything read, so it isn't processed again.
    telegram("getUpdates", offset=updates[-1]["update_id"] + 1, timeout=0)


# ---------------------------------------------------------------- Email

_ses = None


def recipients(row: dict) -> list[str]:
    """The addresses a user chose in Settings, or their sign-in email if they chose none."""
    chosen = [e for e in (row.get("alert_emails") or []) if e]
    return chosen or ([row["email"]] if row.get("email") else [])


def send_email(to: list[str], subject: str, text: str, html: str | None = None) -> bool:
    global _ses
    if not FROM_EMAIL or not to:
        return False
    try:
        _ses = _ses or boto3.client("ses", region_name=AWS_REGION)
        body = {"Text": {"Data": text}}
        if html:
            body["Html"] = {"Data": html}
        _ses.send_email(
            Source=f"NEPSE Alerts <{FROM_EMAIL}>",
            Destination={"ToAddresses": to},
            Message={"Subject": {"Data": subject}, "Body": body},
        )
        return True
    except Exception as error:
        log(f"Email send failed: {error!r}")
        return False


# ---------------------------------------------------------------- Prices

async def fetch_rows() -> list[dict]:
    async with NepseClient() as nepse:
        try:
            log(f"Market open: {await nepse.is_market_open()}")
        except Exception as error:
            log(f"Couldn't read market status ({error!r}), continuing")
        rows = await nepse.today_price()
    if isinstance(rows, dict):
        rows = rows.get("content", [])
    return rows or []


async def fetch_with_retry() -> list[dict]:
    for attempt in (1, 2):
        try:
            return await asyncio.wait_for(fetch_rows(), FETCH_TIMEOUT_SECONDS)
        except Exception as error:
            log(f"Fetch attempt {attempt} failed: {error!r}")
            if attempt == 1:
                await asyncio.sleep(RETRY_DELAY_SECONDS)
    raise RuntimeError("Could not fetch prices from NEPSE")


@dataclass
class Quote:
    symbol: str
    ltp: Decimal
    previous_close: Decimal | None
    seen_low: Decimal   # lowest price traded since the previous run
    seen_high: Decimal  # highest price traded since the previous run

    @property
    def today(self) -> str:
        if not self.previous_close:
            return "—"
        return signed_pct((self.ltp - self.previous_close) / self.previous_close * 100)


def build_quote(symbol, ltp, prev_close, high, low, trade_day, previous) -> Quote:
    """The range traded since the last run: the last price, the new one, and any new day high or low."""
    points = [ltp]
    same_day = previous and previous["trade_date"] == trade_day and previous["source"] == "nepse"
    if same_day:
        points.append(previous["ltp"])
        if high and (previous["day_high"] is None or high > previous["day_high"]):
            points.append(high)
        if low and (previous["day_low"] is None or low < previous["day_low"]):
            points.append(low)
    else:
        points += [p for p in (high, low) if p]
    return Quote(symbol, ltp, prev_close, min(points), max(points))


# ---------------------------------------------------------------- Alerts

def check_plan(plan: dict, q: Quote) -> tuple[list[Message], dict]:
    """Returns the messages to send and the plan's new alert state."""
    low, high, stop = plan["low"], plan["high"], plan["stop"]
    near = plan["near_pct"] / 100
    sell = plan["direction"] == "sell"
    zone_fired, near_fired, stop_fired = plan["zone_fired"], plan["near_fired"], plan["stop_fired"]
    messages = []
    sym = q.symbol
    rng = money(low) if low == high else f"{money(low)} – {money(high)}"
    note = plan["note"] or ""

    # Stop-loss: any trade at or below it since the last run.
    if stop:
        if not stop_fired and q.seen_low <= stop:
            rows = [("Price now", money(q.ltp))]
            if q.seen_low < q.ltp:
                rows.append(("Fell to", money(q.seen_low)))
            rows += [("Your stop-loss", money(stop)), ("Today", q.today)]
            messages.append(Message("stop", "bad", f"{sym} fell to your stop-loss", rows, note))
            stop_fired = True
        elif stop_fired and q.ltp > stop * (1 + REARM):
            stop_fired = False

    # The range itself: any trade inside it since the last run.
    touched = q.seen_low <= high and q.seen_high >= low
    if not zone_fired and touched:
        title = f"{sym} reached your sell target" if sell else f"{sym} dropped into your buy zone"
        rows = [("Price now", money(q.ltp))]
        if not low <= q.ltp <= high:
            rows.append(("Touched", money(q.seen_high if sell else q.seen_low)))
        rows += [("Your target" if sell else "Your buy zone", rng), ("Today", q.today)]
        messages.append(Message("zone", "good", title, rows, note))
        zone_fired = near_fired = True
    elif zone_fired and (q.ltp < low * (1 - REARM) or q.ltp > high * (1 + REARM)):
        zone_fired = False

    # Near the range: within the margin, but not in it.
    if near > 0 and not zone_fired:
        if sell:
            is_near = q.seen_high >= low * (1 - near)
            far_again = q.ltp < low * (1 - near - REARM)
            gap = (low - q.ltp) / q.ltp * 100
            title = f"{sym} is {gap:.1f}% from your sell target"
        else:
            is_near = q.seen_low <= high * (1 + near)
            far_again = q.ltp > high * (1 + near + REARM)
            gap = (q.ltp - high) / q.ltp * 100
            title = f"{sym} is {gap:.1f}% from your buy zone"
        if not near_fired and is_near:
            rows = [
                ("Price now", money(q.ltp)),
                ("Your target" if sell else "Your buy zone", rng),
                ("Distance", f"{gap:.1f}%"),
                ("Today", q.today),
            ]
            footer = "A heads-up only. You'll get a Telegram message if it enters the range."
            if note:
                footer = f"{note}\n{footer}"
            messages.append(Message("near", "info", title, rows, footer))
            near_fired = True
        elif near_fired and far_again:
            near_fired = False

    return messages, {"zone_fired": zone_fired, "near_fired": near_fired, "stop_fired": stop_fired}


def log_alert(conn, plan: dict, kind: str, channel: str, price: Decimal, ok: bool) -> None:
    conn.execute(
        "insert into public.alert_log (user_id, plan_id, symbol, kind, channel, price, ok)"
        " values (%s, %s, %s, %s, %s, %s, %s)",
        (plan["user_id"], plan["id"], plan["symbol"], kind, channel, price, ok),
    )


def deliver(conn, plan: dict, msg: Message, price: Decimal) -> bool:
    """near goes by email; zone and stop by Telegram, with email as the fallback."""
    sent = False
    if msg.kind in ("zone", "stop") and plan["telegram_on"] and plan["chat_id"]:
        sent = send_telegram(plan["chat_id"], msg.telegram(), html=True)
        log_alert(conn, plan, msg.kind, "telegram", price, sent)
    if not sent and plan["email_on"]:
        sent = send_email(recipients(plan), msg.title, msg.text(), msg.html())
        log_alert(conn, plan, msg.kind, "email", price, sent)
    return sent


def run_alerts(url: str, quotes: dict[str, Quote]) -> int:
    if not quotes:
        return 0
    count = 0
    with connect(url) as conn:
        plans = conn.execute(PLANS_SQL, (list(quotes),)).fetchall()
        for plan in plans:
            q = quotes[plan["symbol"]]
            messages, state = check_plan(plan, q)
            delivered = {msg.kind: deliver(conn, plan, msg, q.ltp) for msg in messages}
            # A fired alert stays armed if nothing could be delivered, so it's tried again next run.
            for kind, ok in delivered.items():
                if not ok and (plan["email_on"] or (plan["telegram_on"] and plan["chat_id"])):
                    state[f"{kind}_fired"] = plan[f"{kind}_fired"]
            if any(state[k] != plan[k] for k in state):
                conn.execute(
                    "update public.plans set zone_fired = %s, near_fired = %s, stop_fired = %s where id = %s",
                    (state["zone_fired"], state["near_fired"], state["stop_fired"], plan["id"]),
                )
            count += sum(delivered.values())
        conn.commit()
    return count


# ---------------------------------------------------------------- Main

def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        log("DATABASE_URL is not set")
        return 1

    try:
        link_telegram_chats(url)
    except Exception as error:
        log(f"Telegram linking failed: {error!r}")

    if "--links" in sys.argv:
        return 0

    with connect(url) as conn:
        symbols = {row["symbol"].upper() for row in conn.execute(SYMBOLS_SQL).fetchall()}
    if not symbols:
        log("No tracked symbols, nothing to do")
        return 0

    try:
        rows = asyncio.run(fetch_with_retry())
    except RuntimeError as error:
        log(str(error))
        return 1

    with connect(url) as conn:
        previous = {r["symbol"]: r for r in conn.execute(PREVIOUS_SQL, (list(symbols),)).fetchall()}

    updates, history, quotes = [], [], {}
    for row in rows:
        symbol = str(row.get("symbol") or "").upper()
        if symbol not in symbols:
            continue
        ltp = to_price(row.get("closePrice")) or to_price(row.get("lastUpdatedPrice"))
        price_time = to_time(row.get("lastUpdatedTime"))
        if ltp is None or price_time is None:
            continue
        prev_close = to_price(row.get("previousDayClosePrice"))
        high, low = to_price(row.get("highPrice")), to_price(row.get("lowPrice"))
        trade_day = to_date(row.get("businessDate"))
        updates.append((symbol, ltp, prev_close, price_time, high, low, trade_day))
        history.append((symbol, trade_day, ltp))
        quotes[symbol] = build_quote(symbol, ltp, prev_close, high, low, trade_day, previous.get(symbol))

    changed = 0
    if updates:
        with connect(url) as conn, conn.transaction():
            for params in updates:
                changed += conn.execute(UPSERT_SQL, params).rowcount
            for params in history:
                conn.execute(HISTORY_SQL, params)

    sent = run_alerts(url, quotes)
    log(f"{len(symbols)} symbols tracked, {len(updates)} found, {changed} updated, {sent} alerts sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())