"""Email each user a summary of their plans after the market closes."""

import os
import sys
from datetime import datetime
from decimal import Decimal
from html import escape

import boto3

from update_prices import AWS_REGION, FROM_EMAIL, NEPAL, connect, log, money, recipients, signed_pct

NUDGE = Decimal("3")  # % from target at which a Summary plan gets a "consider Alert" note
GROUPS = [
    ("alert", "Alert", "You get a message the moment these hit."),
    ("summary", "Summary", "Further away. Switch one to Alert when it gets close."),
    ("watch", "Watching", "No alerts."),
]
COLORS = {"good": "#1e7a4c", "bad": "#b3261e", "warn": "#a15c00", "muted": "#62627a"}

PLANS_SQL = """
    select p.user_id, p.symbol, p.direction, p.low, p.high, p.stop, p.mode, p.note, u.email,
           coalesce(n.alert_emails, '{}') as alert_emails
      from public.plans p
      join auth.users u on u.id = p.user_id
      left join public.notify_settings n on n.user_id = p.user_id
     where coalesce(n.summary_on, true)
"""

PRICES_SQL = """
    select symbol, ltp, previous_close, trade_date from public.market_prices where symbol = any(%s)
"""

WEEK_AGO_SQL = """
    select distinct on (symbol) symbol, close
      from public.price_history
     where symbol = any(%s) and trade_date <= %s::date - 7
     order by symbol, trade_date desc
"""


def pct(new: Decimal, old: Decimal | None) -> Decimal | None:
    return (new - old) / old * 100 if old else None


def status(plan: dict, ltp: Decimal) -> tuple[str, Decimal, str]:
    """Words for where the price stands, the distance in % (0 when in range), and a tone."""
    low, high, stop = plan["low"], plan["high"], plan["stop"]
    rng = money(low) if low == high else f"{money(low)} – {money(high)}"
    sell = plan["direction"] == "sell"
    kind = "target" if sell else "buy zone"
    if stop and ltp <= stop:
        return f"Below stop-loss {money(stop)}", Decimal(0), "bad"
    if low <= ltp <= high:
        return f"In {kind} {rng}", Decimal(0), "good"
    if sell:
        if ltp < low:
            gap = (low - ltp) / ltp * 100
            return f"{gap:.1f}% below target {rng}", gap, "muted"
        return f"Above target {rng}", Decimal(0), "good"
    if ltp > high:
        gap = (ltp - high) / ltp * 100
        return f"{gap:.1f}% above buy zone {rng}", gap, "muted"
    return f"Below buy zone {rng}", Decimal(0), "good"


def build(plans: list[dict], prices: dict, week_ago: dict, day: str) -> tuple[str, str, str]:
    groups = {mode: [] for mode, _, _ in GROUPS}
    in_range = near = 0
    for p in plans:
        price = prices.get(p["symbol"])
        if not price:
            continue
        ltp = price["ltp"]
        words, gap, tone = status(p, ltp)
        if p["mode"] != "watch" and gap == 0:
            in_range += 1
        nudge = p["mode"] == "summary" and 0 < gap <= NUDGE
        if nudge:
            near += 1
            tone = "warn"
        groups[p["mode"]].append({
            "symbol": p["symbol"],
            "ltp": money(ltp),
            "today": signed_pct(pct(ltp, price["previous_close"])),
            "week": signed_pct(pct(ltp, week_ago.get(p["symbol"]))),
            "status": "" if p["mode"] == "watch" else words,
            "nudge": "Close to target. Consider switching it to Alert." if nudge else "",
            "tone": tone,
            "gap": gap,
            "note": p["note"] or "",
        })

    overview = []
    if in_range:
        overview.append(f"{in_range} in range")
    if near:
        overview.append(f"{near} close to target")
    subject = f"NEPSE summary, {day}" + (f": {', '.join(overview)}" if overview else "")
    headline = ", ".join(overview).capitalize() + "." if overview else "Nothing in range today."

    # Plain text: one stock per block, easy to read in any mail app.
    text = [f"NEPSE summary, {day}", headline, ""]
    # HTML: one card per stock, symbol and price large.
    html = [
        '<div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:560px;margin:0 auto;padding:24px;color:#22223a">',
        f'<div style="font-size:22px;font-weight:700">NEPSE summary</div>',
        f'<div style="font-size:15px;color:#62627a;margin-top:2px">{escape(day)}</div>',
        f'<div style="font-size:17px;margin:16px 0 8px">{escape(headline)}</div>',
    ]

    for mode, title, line in GROUPS:
        rows = sorted(groups[mode], key=lambda r: r["gap"])
        if not rows:
            continue
        text += [f"== {title.upper()} ==", ""]
        html.append(
            f'<div style="margin:28px 0 4px;font-size:13px;font-weight:700;letter-spacing:.06em;color:#3b3f8f">{title.upper()}</div>'
            f'<div style="font-size:13px;color:#62627a;margin-bottom:8px">{escape(line)}</div>'
        )
        for r in rows:
            text.append(f"{r['symbol']}  {r['ltp']}")
            if r["status"]:
                text.append(f"  {r['status']}")
            text.append(f"  {r['today']} today, {r['week']} this week")
            if r["nudge"]:
                text.append(f"  {r['nudge']}")
            if r["note"]:
                text.append(f"  Note: {r['note']}")
            text.append("")

            color = COLORS[r["tone"]]
            status_line = (
                f'<div style="font-size:15px;font-weight:600;color:{color};margin-top:4px">{escape(r["status"])}</div>'
                if r["status"] else ""
            )
            nudge = (
                f'<div style="font-size:14px;color:{COLORS["warn"]};margin-top:4px">{escape(r["nudge"])}</div>'
                if r["nudge"] else ""
            )
            note = (
                f'<div style="font-size:13px;color:#62627a;margin-top:4px">Note: {escape(r["note"])}</div>'
                if r["note"] else ""
            )
            html.append(
                f'<div style="border:1px solid #e2e2ec;border-left:4px solid {color};border-radius:8px;padding:12px 14px;margin-bottom:10px">'
                '<table style="width:100%;border-collapse:collapse"><tr>'
                f'<td style="font-size:18px;font-weight:700">{escape(r["symbol"])}</td>'
                f'<td style="font-size:18px;font-weight:700;text-align:right">{r["ltp"]}</td>'
                "</tr></table>"
                f"{status_line}"
                f'<div style="font-size:14px;color:#62627a;margin-top:4px">{r["today"]} today &nbsp;·&nbsp; {r["week"]} this week</div>'
                f"{nudge}{note}</div>"
            )

    footer = "Change plans or turn this email off in the tracker, under Plans and Settings."
    text.append(footer)
    html.append(f'<p style="margin-top:28px;font-size:12px;color:#9a9ab0">{footer}</p></div>')
    return subject, "\n".join(text), "".join(html)


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url or not FROM_EMAIL:
        log("DATABASE_URL or ALERT_FROM_EMAIL is not set")
        return 1

    today = datetime.now(NEPAL).date()
    with connect(url) as conn:
        plans = conn.execute(PLANS_SQL).fetchall()
        if not plans:
            log("Summary: no plans")
            return 0
        symbols = sorted({p["symbol"] for p in plans})
        prices = {r["symbol"]: r for r in conn.execute(PRICES_SQL, (symbols,)).fetchall()}
        if not any(r["trade_date"] == today for r in prices.values()):
            log("Summary: no trading today, nothing sent")
            return 0
        week_ago = {r["symbol"]: r["close"] for r in conn.execute(WEEK_AGO_SQL, (symbols, today)).fetchall()}

        by_user: dict = {}
        to_by_user: dict = {}
        for p in plans:
            by_user.setdefault(p["user_id"], []).append(p)
            to_by_user[p["user_id"]] = recipients(p)

        ses = boto3.client("ses", region_name=AWS_REGION)
        day = datetime.now(NEPAL).strftime("%a %-d %b")
        sent = 0
        for user_id, user_plans in by_user.items():
            to = to_by_user[user_id]
            if not to:
                continue
            subject, text, html = build(user_plans, prices, week_ago, day)
            ok = True
            try:
                ses.send_email(
                    Source=f"NEPSE Alerts <{FROM_EMAIL}>",
                    Destination={"ToAddresses": to},
                    Message={
                        "Subject": {"Data": subject},
                        "Body": {"Text": {"Data": text}, "Html": {"Data": html}},
                    },
                )
                sent += 1
            except Exception as error:
                ok = False
                log(f"Summary to a user failed: {error!r}")
            conn.execute(
                "insert into public.alert_log (user_id, symbol, kind, channel, ok)"
                " values (%s, 'ALL', 'summary', 'email', %s)",
                (user_id, ok),
            )
        conn.commit()

    log(f"Summary: {sent} of {len(by_user)} emails sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())