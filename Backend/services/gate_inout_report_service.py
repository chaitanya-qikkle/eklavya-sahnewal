"""
Gate In / Gate Out Email Report  (HTML card + Excel attachment)
---------------------------------------------------------------
Data sirf ek procedure se aata hai: GET_GATEIN_REPORT
    @Type = 'GateIn'  -> Gate In
    @Type = 'GateOut' -> Gate Out
Window: pichhle din ka pura data (00:00:00 se 23:59:59).
Email card aur Excel: sirf Empty / Export.
"""

import io
import os
import smtplib
import logging
from datetime import datetime, timedelta
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from utils.db_utils import SQLManager

logger = logging.getLogger(__name__)

PROC_REPORT = "GET_GATEIN_REPORT"


# ══════════════════════════════════════════════════════════════════════════════
# CONFIG (.env se har baar fresh)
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
        "to": _split_emails(os.getenv("GATE_REPORT_RECIPIENTS")
                            or os.getenv("REPORT_RECIPIENTS", "adil.sayyad@qikkle.com")),
        "cc": _split_emails(os.getenv("GATE_REPORT_CC") or os.getenv("REPORT_CC", "")),
        "gin_procs":  _split_emails(os.getenv("GATE_IN_EXCEL_PROCESSES",  "Empty,Export")),
        "gout_procs": _split_emails(os.getenv("GATE_OUT_EXCEL_PROCESSES", "Empty,Export")),
    }


def get_report_window(tz: str):
    """Pichhla pura din. Jaise 05 tarikh ko chalaye to 04 00:00:00 se 04 23:59:59."""
    now = datetime.now(ZoneInfo(tz)).replace(tzinfo=None)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # 997 ms = SQL DATETIME ka din ka aakhri time
    return today - timedelta(days=1), today - timedelta(milliseconds=3)


# ══════════════════════════════════════════════════════════════════════════════
# DATA FETCHING
# ══════════════════════════════════════════════════════════════════════════════

def _sql_dt(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds")


def _fetch_report(from_dt: datetime, to_dt: datetime,
                  movement: str) -> Optional[List[Dict[str, Any]]]:
    """movement = 'GateIn' / 'GateOut'. Fail hone par None (khali data se alag)."""
    # Saari values code me hi banti hain (user input nahi)
    query = (
        f"EXEC dbo.{PROC_REPORT} "
        f"@fromDate='{_sql_dt(from_dt)}', @toDate='{_sql_dt(to_dt)}', "
        f"@ContainerNo='', @Type='{movement}', @PlantId=0"
    )
    db = None
    try:
        db = SQLManager()
        logger.info("Running: %s", query)
        result = db.execute_query(query, fetch_all=False)
        if result.get("status") != "success":
            logger.error("[%s] Procedure failed: %s", movement, result.get("message"))
            return None
        data = result.get("data", [])
        rows = data if isinstance(data, list) else []
        logger.info("[%s] rows fetched: %d", movement, len(rows))
        return rows
    except Exception as exc:
        logger.exception("[%s] Error: %s", movement, exc)
        return None
    finally:
        if db:
            db.close_connection()


# ══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _get(row: Dict[str, Any], *names: str) -> Any:
    lowered = {str(k).lower(): v for k, v in row.items()}
    for n in names:
        if n.lower() in lowered:
            return lowered[n.lower()]
    return None


def _norm(v: Any) -> str:
    return str(v or "").strip().upper()


def _size_value(v: Any) -> Any:
    digits = "".join(ch for ch in str(v or "") if ch.isdigit())
    return int(digits) if digits else (v or "")


def build_pivot(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Container rows -> Process total, uske niche Mode wise count, last me Grand Total."""
    def new_line(label, is_process=False, is_grand=False):
        return {"label": label, "n40": 0, "n20": 0, "total": 0,
                "is_process": is_process, "is_grand": is_grand}

    def add(line, size):
        line["total"] += 1
        if size == 40:
            line["n40"] += 1
        elif size == 20:
            line["n20"] += 1

    grand = new_line("Grand Total", is_grand=True)
    groups: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        process = str(_get(r, "Process") or "").strip().title() or "(Blank)"
        mode = str(_get(r, "Mode") or "").strip().title() or "(Blank)"
        size = _size_value(_get(r, "ContainerSize"))
        group = groups.setdefault(process, {"line": new_line(process, True), "modes": {}})
        mode_line = group["modes"].setdefault(mode, new_line(mode))
        for line in (group["line"], mode_line, grand):
            add(line, size)

    lines: List[Dict[str, Any]] = []
    for process in sorted(groups):
        lines.append(groups[process]["line"])
        lines.extend(groups[process]["modes"][m] for m in sorted(groups[process]["modes"]))
    lines.append(grand)
    return lines


def filter_detail_rows(rows: List[Dict[str, Any]],
                       allowed: List[str]) -> List[Dict[str, Any]]:
    """Sirf allowed process. Allowed list ke order me; andar procedure ka order (latest pehle)."""
    order = {_norm(a): i for i, a in enumerate(allowed)}
    kept = [r for r in rows if _norm(_get(r, "Process")) in order]
    kept.sort(key=lambda r: order[_norm(_get(r, "Process"))])
    return kept


# ══════════════════════════════════════════════════════════════════════════════
# EXCEL
# ══════════════════════════════════════════════════════════════════════════════

_GREEN      = "77933C"
_LIGHT      = "C4D79B"
_HDR_FILL   = PatternFill("solid", fgColor=_GREEN)
_PROC_FILL  = PatternFill("solid", fgColor=_LIGHT)
_HDR_FONT   = Font(bold=True, color="FFFFFF")
_THIN       = Side(style="thin", color="000000")
_BORDER     = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_CENTER     = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _write_summary_sheet(ws, title: str, lines: List[Dict[str, Any]]) -> None:
    for i, h in enumerate([title, 40, 20, "Grand Total"], start=1):
        c = ws.cell(row=3, column=i, value=h)
        c.fill, c.font, c.alignment, c.border = _HDR_FILL, _HDR_FONT, _CENTER, _BORDER

    for r, ln in enumerate(lines, start=4):
        is_proc, is_grand = ln["is_process"], ln["is_grand"]
        show_all = is_proc or is_grand
        vals = [ln["label"]] + [ln[k] if (show_all or ln[k]) else None
                                for k in ("n40", "n20", "total")]
        for i, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=i, value=v)
            c.alignment, c.border = _CENTER, _BORDER
            if is_proc:
                c.fill, c.font = _PROC_FILL, Font(bold=True, color="3B5323")
            elif is_grand:
                c.font = Font(bold=True)
        if not show_all:
            ws.cell(row=r, column=1).alignment = Alignment(horizontal="left", indent=1,
                                                           vertical="center")
    for col, w in zip("ABCD", [22, 14, 10, 13]):
        ws.column_dimensions[col].width = w


DETAIL_HEADERS = ["#", "Container No", "Size", "Type", "Process", "Document No",
                  "Booking No", "Shipping Line", "Mode", "Status", "Gate Name",
                  "Location", "Trailer No", "Gate In Date", "Gate Out Date",
                  "TAT Hours", "TAT Days"]
DETAIL_WIDTHS = [6, 18, 8, 9, 12, 24, 24, 18, 10, 11, 14, 18, 16, 19, 19, 13, 14]


def _write_detail_sheet(ws, rows: List[Dict[str, Any]]) -> None:
    for i, h in enumerate(DETAIL_HEADERS, start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.fill, c.font, c.alignment, c.border = _HDR_FILL, _HDR_FONT, _CENTER, _BORDER

    counter: Dict[str, int] = {}
    for n, r in enumerate(rows, start=2):
        proc = str(_get(r, "Process") or "").strip()
        counter[_norm(proc)] = counter.get(_norm(proc), 0) + 1
        vals = [
            counter[_norm(proc)],
            _get(r, "ContainerNo"),
            _size_value(_get(r, "ContainerSize")),
            _get(r, "ContainerType"),
            proc.title(),
            _get(r, "DocumentNo"),
            _get(r, "BookingNo"),
            _get(r, "ShippingLine"),
            _get(r, "Mode"),
            _get(r, "ContainerStatus"),
            _get(r, "GateName"),
            _get(r, "ContainerLocationName"),
            _get(r, "TrailerNo"),
            _get(r, "GateInDate"),
            _get(r, "GateOutDate"),
            _get(r, "INTAT"),     # ConvertHHMMSS
            _get(r, "OUTTAT"),    # ConvertDDHHMMSS
        ]
        for i, v in enumerate(vals, start=1):
            c = ws.cell(row=n, column=i, value=v)
            if isinstance(v, datetime):
                c.number_format = "dd-mm-yyyy hh:mm"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(DETAIL_HEADERS))}{max(len(rows), 1) + 1}"
    for i, w in enumerate(DETAIL_WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def build_excel_report(kind: str, details: List[Dict[str, Any]]) -> bytes:
    """kind = 'IN' / 'OUT'. Summary tab aur detail tab dono same rows se bante hain."""
    label = "Gate In" if kind == "IN" else "Gate Out"
    wb = Workbook()
    ws = wb.active
    ws.title = label.upper()
    _write_summary_sheet(ws, f"{label} Report", build_pivot(details))
    _write_detail_sheet(wb.create_sheet(f"{label.upper()} REPORT"), details)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ══════════════════════════════════════════════════════════════════════════════
# HTML EMAIL
# ══════════════════════════════════════════════════════════════════════════════

_TBL = ("border-collapse:collapse;width:100%;max-width:460px;"
        "font-family:Arial,Helvetica,sans-serif;font-size:13px;")
_HC = f"background:#{_GREEN};color:#ffffff;font-weight:700;padding:8px 12px;border:1px solid #000000;"
_BC = "padding:7px 12px;border:1px solid #000000;color:#000000;"


def _build_pivot_table(title: str, lines: List[Dict[str, Any]]) -> str:
    if len(lines) <= 1:
        return (f"<p style='color:#888;font-style:italic;font-family:Arial;'>"
                f"No {title.lower()} data for this day.</p>")

    head = (
        f'<tr><th style="{_HC}text-align:left;">{title}</th>'
        f'<th style="{_HC}text-align:center;">40</th>'
        f'<th style="{_HC}text-align:center;">20</th>'
        f'<th style="{_HC}text-align:center;">Grand Total</th></tr>'
    )

    body = ""
    for ln in lines:
        is_proc, is_grand = ln["is_process"], ln["is_grand"]
        show_all = is_proc or is_grand
        if is_proc:
            style = f"{_BC}background:#{_LIGHT};font-weight:700;color:#3b5323;"
        elif is_grand:
            style = f"{_BC}font-weight:700;"
        else:
            style = _BC
        pad = "" if show_all else "padding-left:28px;"
        tds = f'<td style="{style}{pad}text-align:left;">{ln["label"]}</td>'
        for key in ("n40", "n20", "total"):
            v = ln[key] if (show_all or ln[key]) else ""
            tds += f'<td style="{style}text-align:center;">{v}</td>'
        body += f"<tr>{tds}</tr>"

    return f'<table cellpadding="0" cellspacing="0" border="0" style="{_TBL}">{head}{body}</table>'


def _section_label(text: str) -> str:
    return (f'<div style="display:inline-block;background:#ebf1de;'
            f'border-left:4px solid #{_GREEN};padding:7px 14px;border-radius:4px;">'
            f'<span style="font-size:14px;font-weight:700;color:#4f6228;">{text}</span></div>')


def build_full_email_html(gin_lines, gout_lines, window_text: str,
                          attachment_names: List[str]) -> str:
    gin_t = _build_pivot_table("Gate In Report", gin_lines)
    gout_t = _build_pivot_table("Gate Out Report", gout_lines)

    attach = ""
    if attachment_names:
        names = " &nbsp;|&nbsp; ".join(f"<strong>{n}</strong>" for n in attachment_names)
        attach = (
            '<tr><td style="padding:0 32px 24px;">'
            '<p style="margin:0;font-size:13px;color:#444;">'
            f'📎 Excel attached: {names}</p></td></tr>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
  <title>Gate In / Gate Out Report</title>
</head>
<body style="margin:0;padding:0;background:#f4f6f8;font-family:Arial,Helvetica,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0"
         style="background:#f4f6f8;padding:30px 0;">
    <tr><td align="center">
      <table width="620" cellpadding="0" cellspacing="0" border="0"
             style="background:#ffffff;border-radius:12px;
                    box-shadow:0 4px 16px rgba(0,0,0,0.10);
                    overflow:hidden;max-width:620px;width:100%;">
        <tr><td style="padding:24px 32px 4px;">
          <p style="margin:0;font-size:12px;color:#666;">
            Segment-wise report &nbsp;|&nbsp; {window_text}
          </p>
        </td></tr>
        <tr><td style="padding:12px 32px 12px;">{_section_label("Gate In")}</td></tr>
        <tr><td style="padding:0 32px 28px;">{gin_t}</td></tr>
        <tr><td style="padding:0 32px;"><hr style="border:none;border-top:1px solid #e8e8e8;margin:0;"/></td></tr>
        <tr><td style="padding:24px 32px 12px;">{_section_label("Gate Out")}</td></tr>
        <tr><td style="padding:0 32px 28px;">{gout_t}</td></tr>
        {attach}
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

def send_gate_in_out_report() -> bool:
    cfg = _load_config()
    to_list, cc_list = cfg["to"], cfg["cc"]
    logger.info("Gate report config -> TO: %s | CC: %s", to_list, cc_list)

    if not to_list:
        logger.error("No recipients. Set GATE_REPORT_RECIPIENTS in .env")
        return False
    if not cfg["user"] or not cfg["password"]:
        logger.error("SMTP credentials missing. Set SMTP_USER and SMTP_PASSWORD in .env")
        return False

    from_dt, to_dt = get_report_window(cfg["tz"])
    window_text = f"{from_dt:%d %b %Y} 12:00 AM – {to_dt:%d %b %Y %I:%M %p}"

    # 1. fetch
    gin_rows  = _fetch_report(from_dt, to_dt, "GateIn")
    gout_rows = _fetch_report(from_dt, to_dt, "GateOut")
    if gin_rows is None or gout_rows is None:
        logger.error("Data fetch failed — khali report nahi bhej rahe")
        return False

    # 2. Email card aur Excel dono: sirf Empty / Export (Blank, Import nahi)
    gin_rows  = filter_detail_rows(gin_rows,  cfg["gin_procs"])
    gout_rows = filter_detail_rows(gout_rows, cfg["gout_procs"])
    attachments = []
    for kind, rows, allowed in (("IN", gin_rows, cfg["gin_procs"]),
                                ("OUT", gout_rows, cfg["gout_procs"])):
        name = f"Gate{kind.title()}Report_{from_dt:%Y-%m-%d}.xlsx"
        try:
            attachments.append((name, build_excel_report(kind, rows)))
            logger.info("Excel built: %s (%d rows, filter %s)", name, len(rows), allowed)
        except Exception as exc:
            logger.exception("Excel %s failed — sending without it: %s", name, exc)

    # 3. email
    subject = f"Gate In / Gate Out Report — {from_dt:%d %B %Y}"
    html_body = build_full_email_html(build_pivot(gin_rows), build_pivot(gout_rows),
                                      window_text, [n for n, _ in attachments])
    plain = (
        f"Gate In / Gate Out Report — {window_text}\n\n"
        f"Gate In containers  : {len(gin_rows)}\n"
        f"Gate Out containers : {len(gout_rows)}\n\n"
        "Please view this email in an HTML-capable mail client for the full report."
    )

    msg = MIMEMultipart("mixed")
    msg["Subject"] = subject
    msg["From"] = cfg["user"]
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)

    body = MIMEMultipart("alternative")
    body.attach(MIMEText(plain, "plain"))
    body.attach(MIMEText(html_body, "html"))
    msg.attach(body)

    for name, data in attachments:
        part = MIMEApplication(
            data,
            _subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            Name=name,
        )
        part.add_header("Content-Disposition", "attachment", filename=name)
        msg.attach(part)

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

        if refused:
            logger.error("SMTP server REFUSED these recipients: %s", refused)
        logger.info("Gate report (%s) sent TO: %s", window_text, ", ".join(to_list))
        if cc_list:
            logger.info("Gate report sent CC: %s", ", ".join(cc_list))
        return True

    except smtplib.SMTPAuthenticationError:
        logger.error("SMTP auth failed — for Gmail use an App Password")
        return False
    except smtplib.SMTPException as exc:
        logger.exception("SMTP error: %s", exc)
        return False
    except Exception as exc:
        logger.exception("Unexpected error sending gate report: %s", exc)
        return False