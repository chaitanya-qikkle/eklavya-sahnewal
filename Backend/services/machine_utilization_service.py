"""
Machine Utilization Email Report
--------------------------------
Har roz subah pichle poore din (00:00 - 23:59) ka machine utilization
data email karta hai.  Example: 5 Dec ko 10:00 AM -> 4 Dec ka data.
Excel attachment NAHI hai — sirf HTML table email.

Email table me sirf 3 columns: Equipment, Total Moves, Utilization %
Stored procedure: GET_MACHINE_UTILIZATION_AUTOMAIL @FromDate, @ToDate
"""

import os
import smtplib
import logging
from datetime import datetime, timedelta, date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import List, Dict, Any
from zoneinfo import ZoneInfo

try:                                   # .env ko hamesha send ke time par fresh load karo
    from dotenv import load_dotenv
except ImportError:                    # python-dotenv na ho to bhi chalega
    load_dotenv = None

from utils.db_utils import SQLManager

logger = logging.getLogger(__name__)

PROC_MACHINE_UTILIZATION = "GET_MACHINE_UTILIZATION_AUTOMAIL"

# (db column, header label, align)
COLUMNS = [
    ("EquipmentNo",           "Equipment",      "left"),
    ("TotalMoves",            "Total Moves",    "center"),
    ("PercentageUtilization", "Utilization %",  "center"),
]
_DECIMAL_COLS = {"PercentageUtilization"}


# ══════════════════════════════════════════════════════════════════════════════
# CONFIG  (har baar .env se fresh padhta hai — import ke time par nahi)
# ══════════════════════════════════════════════════════════════════════════════

def _split_emails(value: str) -> List[str]:
    return [e.strip() for e in (value or "").replace(";", ",").split(",") if e.strip()]


def _load_config() -> Dict[str, Any]:
    if load_dotenv:
        load_dotenv(override=True)
    return {
        "host":     os.getenv("SMTP_HOST", "smtp.gmail.com"),
        "port":     int(os.getenv("SMTP_PORT", "587")),
        "user":     os.getenv("SMTP_USER", ""),
        "password": os.getenv("SMTP_PASSWORD", ""),
        "use_tls":  os.getenv("SMTP_USE_TLS", "true").lower() == "true",
        "tz":       os.getenv("REPORT_TIMEZONE", "Asia/Kolkata"),
        "to": _split_emails(os.getenv("MACHINE_REPORT_RECIPIENTS")
                            or os.getenv("REPORT_RECIPIENTS", "adil.sayyad@qikkle.com")),
        "cc": _split_emails(os.getenv("MACHINE_REPORT_CC")
                            or os.getenv("REPORT_CC", "")),
    }


def get_report_date(tz: str = "Asia/Kolkata") -> date:
    """Report ki date = kal. Test ke liye .env me REPORT_DATE=2026-12-04 de sakte ho."""
    override = os.getenv("REPORT_DATE", "").strip()
    if override:
        return datetime.strptime(override, "%Y-%m-%d").date()
    return datetime.now(ZoneInfo(tz)).date() - timedelta(days=1)


# ══════════════════════════════════════════════════════════════════════════════
# DATA FETCHING
# ══════════════════════════════════════════════════════════════════════════════

def fetch_machine_utilization_data(report_date: date) -> List[Dict[str, Any]]:
    d = report_date.strftime("%Y-%m-%d")
    db = SQLManager()
    try:
        result = db.execute_query(
            f"EXEC {PROC_MACHINE_UTILIZATION} '{d}', '{d}'",
            fetch_all=False,
        )
        if result.get("status") != "success":
            logger.error("[%s] Procedure failed: %s",
                         PROC_MACHINE_UTILIZATION, result.get("message"))
            return []
        data = result.get("data", [])
        rows = data if isinstance(data, list) else []
        logger.info("Machine utilization rows fetched: %d (date %s)", len(rows), d)
        return rows
    except Exception as exc:
        logger.exception("[%s] Error: %s", PROC_MACHINE_UTILIZATION, exc)
        return []
    finally:
        db.close_connection()


# ══════════════════════════════════════════════════════════════════════════════
# HTML BUILDER
# ══════════════════════════════════════════════════════════════════════════════

_TH = "padding:10px 14px;font-weight:600;font-size:13px;white-space:nowrap;"
_TD = "padding:9px 14px;font-size:13px;border-bottom:1px solid #bbdefb;color:#0d2b4a;"
_TABLE = (
    "border-collapse:collapse;width:100%;"
    "border-radius:8px;overflow:hidden;"
    "box-shadow:0 2px 8px rgba(0,0,0,0.10);"
    "font-family:Arial,Helvetica,sans-serif;"
)


def _get(row: Dict[str, Any], name: str) -> Any:
    for k, v in row.items():
        if str(k).lower() == name.lower():
            return v
    return None


def _num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _fmt(col: str, value: Any) -> str:
    if value is None:
        return ""
    if col in _DECIMAL_COLS:
        return f"{_num(value):.2f}"
    return str(value)


def build_machine_table(rows: List[Dict[str, Any]]) -> str:
    if not rows:
        return ("<p style='color:#888;font-style:italic;'>"
                "No machine utilization data available for this date.</p>")

    header = "".join(
        f'<th style="{_TH}text-align:{align};background:#0b3d91;color:#ffffff;">{label}</th>'
        for _, label, align in COLUMNS
    )

    body = ""
    for idx, row in enumerate(rows):
        bg = "#eaf3ff" if idx % 2 == 0 else "#ffffff"
        cells = "".join(
            f'<td style="{_TD}text-align:{align};">{_fmt(col, _get(row, col))}</td>'
            for col, _, align in COLUMNS
        )
        body += f'<tr style="background:{bg};">{cells}</tr>'

    # Grand total row (sirf Total Moves ka sum)
    total_moves = int(sum(_num(_get(r, "TotalMoves")) for r in rows))
    cells = ""
    for i, (col, _, align) in enumerate(COLUMNS):
        txt = "Grand Total" if i == 0 else (str(total_moves) if col == "TotalMoves" else "")
        cells += f'<td style="{_TD}text-align:{align};font-weight:700;">{txt}</td>'
    body += f'<tr style="background:#bbdefb;">{cells}</tr>'

    return (f'<table cellpadding="0" cellspacing="0" border="0" style="{_TABLE}">'
            f'<thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>')


def build_full_email_html(rows: List[Dict[str, Any]], report_date: date) -> str:
    date_str = report_date.strftime("%d %B %Y")
    table = build_machine_table(rows)

    label = (
        '<div style="display:inline-block;background:#e3f0ff;'
        'border-left:4px solid #0b3d91;padding:7px 14px;border-radius:4px;">'
        '<span style="font-size:14px;font-weight:700;color:#0b3d91;">'
        f'Machine Utilization — {date_str}</span></div>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
  <title>Machine Utilization Report</title>
</head>
<body style="margin:0;padding:0;background:#f4f6f8;font-family:Arial,Helvetica,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0"
         style="background:#f4f6f8;padding:30px 0;">
    <tr><td align="center">

      <table width="620" cellpadding="0" cellspacing="0" border="0"
             style="background:#ffffff;border-radius:12px;
                    box-shadow:0 4px 16px rgba(0,0,0,0.10);
                    overflow:hidden;max-width:620px;width:100%;">

        <tr><td style="padding:24px 32px 12px;">{label}</td></tr>
        <tr><td style="padding:0 32px 28px;">{table}</td></tr>

        <tr>
          <td style="background:#f8faf9;padding:16px 32px;border-top:1px solid #e0e0e0;">
            <p style="margin:0;color:#888;font-size:12px;text-align:center;">
              This is an automated email generated by the
              <strong>YMS — Yard Management System</strong>.
              Please do not reply to this email.
            </p>
          </td>
        </tr>

      </table>

    </td></tr>
  </table>
</body>
</html>"""


# ══════════════════════════════════════════════════════════════════════════════
# MAIN ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def send_machine_utilization_report() -> bool:
    """Fetches yesterday's data, builds the HTML email and sends it (no Excel)."""
    cfg = _load_config()
    to_list, cc_list = cfg["to"], cfg["cc"]

    # Config kya mila — log me dikhega, isse CC ka issue turant pakad me aayega
    logger.info("Machine report config -> TO: %s | CC: %s", to_list, cc_list)

    if not to_list:
        logger.error("No recipients configured. Set MACHINE_REPORT_RECIPIENTS in .env")
        return False
    if not cfg["user"] or not cfg["password"]:
        logger.error("SMTP credentials missing. Set SMTP_USER and SMTP_PASSWORD in .env")
        return False

    report_date = get_report_date(cfg["tz"])
    rows = fetch_machine_utilization_data(report_date)

    date_str = report_date.strftime("%d %B %Y")
    subject = f"Machine Utilization Report — {date_str}"
    html_body = build_full_email_html(rows, report_date)
    plain_text = (
        f"Machine Utilization Report — {date_str}\n\n"
        f"Machines : {len(rows)}\n\n"
        "Please view this email in an HTML-capable mail client for the full report."
    )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = cfg["user"]
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    msg.attach(MIMEText(plain_text, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    # duplicate hata ke TO + CC dono ko actual delivery
    all_recipients = list(dict.fromkeys(to_list + cc_list))

    try:
        if cfg["use_tls"]:
            server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=30)
            server.ehlo()
            server.starttls()
            server.ehlo()
        else:
            server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=30)

        server.login(cfg["user"], cfg["password"])
        refused = server.sendmail(cfg["user"], all_recipients, msg.as_string())
        server.quit()

        if refused:   # kuch addresses server ne reject kiye
            logger.error("SMTP server REFUSED these recipients: %s", refused)

        logger.info("Machine report (%s) sent TO: %s", date_str, ", ".join(to_list))
        if cc_list:
            logger.info("Machine report sent CC: %s", ", ".join(cc_list))
        return True

    except smtplib.SMTPAuthenticationError:
        logger.error("SMTP auth failed — for Gmail use an App Password, not your account password")
        return False
    except smtplib.SMTPException as exc:
        logger.exception("SMTP error: %s", exc)
        return False
    except Exception as exc:
        logger.exception("Unexpected error sending machine report: %s", exc)
        return False