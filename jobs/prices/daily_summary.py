"""Email each user a summary of their plans after the market closes."""

import os
import sys
from datetime import datetime
from decimal import Decimal
from html import escape

import boto3

from update_prices import FROM_EMAIL, NEPAL, connect, log, money

NUDGE = Decimal("3")  # % from target at which a Summary plan gets a "consider Alert" note
GROUPS = [("alert", "Alert"), ("summary", "Summary"), ("watch", "Watching")]

PLANS_SQL = """
    select p.user_id, p.symbol, p.direction, p.low, p.high, p.stop, p.mode, p.note, u.email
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


def fmt_pct(value: Decimal | None, label: str) -> str:
    if value is None:
        return f"— {label}"
    sign = "+" if value >= 0 else "−"
    return f"{sign}{abs(value):.1f}% {label}"


def status(plan: dict, ltp: Decimal) -> tuple[str, Decimal]:
    """Words for where the price stands, and the distance in % (0 when in range), for sorting."""
    low, high, stop = plan["low"], plan["high"], plan["stop"]
    rng = money(low) if low == high else f"{money(low)}–{money(high)}"
    if stop and ltp <= stop:
        return f"Below stop-loss ({money(stop)})", Decimal(0)
    if low <= ltp <= high:
        return f"In range ({rng})", Decimal(0)
    if plan["direction"] == "sell":
        if ltp < low:
            gap = (low - ltp) / ltp * 100
            return f"{gap:.1f}% below target ({rng})", gap
        return f"Above target ({rng})", Decimal(0)
    if ltp > high:
        gap = (ltp - high) / ltp * 100
        return f"{gap:.1f}% above buy zone ({rng})", gap
    return f"Below buy zone ({rng})", Decimal(0)


def build(plans: list[dict], prices: dict, week_ago: dict, day: str) -> tuple[str, str, str]:
    groups = {mode: [] for mode, _ in GROUPS}
    in_range = near = 0
    for p in plans:
        price = prices.get(p["symbol"])
        if not price:
            continue
        ltp = price["ltp"]
        words, gap = status(p, ltp)
        if gap == 0 and p["mode"] != "watch":
            in_range += 1
        nudge = p["mode"] == "summary" and 0 < gap <= NUDGE
        if nudge:
            near += 1
            words += "  ← close: consider Alert"
        groups[p["mode"]].append({
            "symbol": p["symbol"],
            "ltp": money(ltp),
            "today": fmt_pct(pct(ltp, price["previous_close"]), "today"),
            "week": fmt_pct(pct(ltp, week_ago.get(p["symbol"])), "this week"),
            "status": "" if p["mode"] == "watch" else words,
            "gap": gap,
            "note": p["note"] or "",
        })

    parts = []
    if in_range:
        parts.append(f"{in_range} in range")
    if near:
        parts.append(f"{near} near")
    subject = f"NEPSE summary, {day}" + (f": {', '.join(parts)}" if parts else "")

    text, html = [], []
    for mode, title in GROUPS:
        rows = sorted(groups[mode], key=lambda r: r["gap"])
        if not rows:
            continue
        text.append(title.upper())
        html.append(f'<h3 style="margin:20px 0 6px;font:600 14px sans-serif;color:#3b3f8f">{title}</h3>'
                    '<table style="border-collapse:collapse;font:14px sans-serif;color:#22223a">')
        for r in rows:
            text.append(f"{r['symbol']:<8} {r['ltp']:>10}   {r['today']:<14} {r['week']:<18} {r['status']}")
            note = f'<div style="color:#62627a;font-size:12px">{escape(r["note"])}</div>' if r["note"] else ""
            html.append(
                "<tr>"
                f'<td style="padding:6px 14px 6px 0;font-weight:600">{escape(r["symbol"])}{note}</td>'
                f'<td style="padding:6px 14px 6px 0;text-align:right">{r["ltp"]}</td>'
                f'<td style="padding:6px 14px 6px 0;color:#62627a">{r["today"]}</td>'
                f'<td style="padding:6px 14px 6px 0;color:#62627a">{r["week"]}</td>'
                f'<td style="padding:6px 0">{escape(r["status"])}</td>'
                "</tr>"
            )
        text.append("")
        html.append("</table>")

    footer = "Change plans or turn this email off in the tracker: Plans, and Settings."
    text.append(footer)
    html.append(f'<p style="margin-top:24px;font:12px sans-serif;color:#62627a">{footer}</p>')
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
        for p in plans:
            by_user.setdefault((p["user_id"], p["email"]), []).append(p)

                ses = boto3.client("ses", region_name=os.environ.get("AWS_REGION", "ap-south-1"))
        day = datetime.now(NEPAL).strftime("%a %-d %b")
        sent = 0
        for (user_id, email), user_plans in by_user.items():
            subject, text, html = build(user_plans, prices, week_ago, day)
            ok = True
            try:
                ses.send_email(
                    Source=f"NEPSE Alerts <{FROM_EMAIL}>",
                    Destination={"ToAddresses": [email]},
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