"""
OCR INVENTORY 24 HRS REPORT  —  new email service
-------------------------------------------------
Mail body : Process-wise yard inventory (20 / 40 / Grand Total)
            <- GET_PROCESS_WISE_YARDINVENTORY_AUTOMAIL
Attachment: INVENTORY.xlsx
            Sheet1              -> same summary table (pivot style)
            Container Inventory -> full container list
            <- GET_CONTAINERLIVESTATUS (page loop, PlantID=0)

.env (optional, SMTP wala purane service jaisa hi use hota hai):
    SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASSWORD / SMTP_USE_TLS
    OCR_INV_RECIPIENTS   a@x.com,b@x.com   (default: REPORT_RECIPIENTS)
    OCR_INV_CC           c@x.com
"""

import io
import logging
import os
import smtplib
from datetime import datetime
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from utils.db_utils import SQLManager

logger = logging.getLogger(__name__)

# ── SMTP / recipients ─────────────────────────────────────────────────────────
SMTP_HOST     = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT     = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER     = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_USE_TLS  = os.getenv("SMTP_USE_TLS", "true").lower() == "true"


def _split(v: str) -> List[str]:
    return [e.strip() for e in v.split(",") if e.strip()]


OCR_RECIPIENTS: List[str] = _split(
    os.getenv("OCR_INV_RECIPIENTS")
    or os.getenv("REPORT_RECIPIENTS", "adil.sayyad@qikkle.com")
)
OCR_CC: List[str] = _split(os.getenv("OCR_INV_CC", ""))

EXCEL_FILE_NAME = os.getenv("OCR_INV_EXCEL_NAME", "INVENTORY.xlsx")

PROC_PROCESS_SUMMARY = "GET_PROCESS_WISE_YARDINVENTORY_AUTOMAIL"
PROC_CONTAINER_LIST  = "GET_CONTAINERLIVESTATUS"   # existing proc (paged, 15 rows/page)
CONTAINER_PAGE_SIZE  = 15                           # proc ke andar OFFSET 15 fixed hai
MAX_PAGES            = 2000                         # safety limit


# ══════════════════════════════════════════════════════════════════════════════
# DATA FETCHING
# ══════════════════════════════════════════════════════════════════════════════

def _exec_proc(proc_name: str, args: str = "") -> List[Dict[str, Any]]:
    """Executes a stored procedure and returns the first result set."""
    db = SQLManager()
    try:
        result = db.execute_query(f"EXEC {proc_name} {args}".strip(), fetch_all=False)
        if result.get("status") != "success":
            logger.error("[%s] Procedure failed: %s", proc_name, result.get("message"))
            return []
        data = result.get("data", [])
        return data if isinstance(data, list) else []
    except Exception as exc:
        logger.exception("[%s] Error: %s", proc_name, exc)
        return []
    finally:
        db.close_connection()


def fetch_all_containers() -> List[Dict[str, Any]]:
    """
    GET_CONTAINERLIVESTATUS (@PageIndex, @SearchFor='', @PlantID=0) ko page 1,2,3...
    ke loop me call karke saare containers jodta hai. Jis page me 15 se kam rows
    aayein wahi last page hai. Proc me koi change nahi.
    """
    all_rows: List[Dict[str, Any]] = []
    seen = set()
    for page in range(1, MAX_PAGES + 1):
        rows = _exec_proc(
            PROC_CONTAINER_LIST,
            f"@PageIndex={page}, @SearchFor='', @PlantID=0",
        )
        for r in rows:
            key = _get(r, "ContainerNo", "ContNo")
            if key in seen:          # pages ke beech duplicate aaye to skip
                continue
            seen.add(key)
            all_rows.append(r)
        if len(rows) < CONTAINER_PAGE_SIZE:
            break
    else:
        logger.warning("MAX_PAGES reached — container list may be incomplete")
    return all_rows


def _get(row: Dict[str, Any], *names: str) -> Any:
    """Case-insensitive column lookup."""
    lowered = {str(k).lower(): v for k, v in row.items()}
    for n in names:
        if n.lower() in lowered:
            return lowered[n.lower()]
    return None


def _to_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _norm_summary(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """[{label, n20, n40, total}] — Grand Total row (agar proc ne di ho) hata deta hai."""
    out = []
    for r in rows:
        label = str(_get(r, "PROCESS", "ProcessName") or "").strip()
        if not label or "total" in label.lower():
            continue
        n20 = _to_int(_get(r, "SIZE20"))
        n40 = _to_int(_get(r, "SIZE40"))
        total = _to_int(_get(r, "TOTAL")) or (n20 + n40)
        out.append({"label": label, "n20": n20, "n40": n40, "total": total})
    return out


# ══════════════════════════════════════════════════════════════════════════════
# EXCEL
# ══════════════════════════════════════════════════════════════════════════════

_FONT       = "Calibri"
_GREEN      = PatternFill("solid", fgColor="76933C")
_WHITE_BOLD = Font(name=_FONT, bold=True, color="FFFFFF")
_BOLD       = Font(name=_FONT, bold=True)
_NORMAL     = Font(name=_FONT)
_THIN       = Side(style="thin", color="000000")
_BORDER     = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_CENTER     = Alignment(horizontal="center", vertical="center")

# (Excel header, SP column names, width, is_datetime)
DETAIL_COLUMNS = [
    ("Container No",     ("ContainerNo", "ContNo"),        14, False),
    ("Container Size",   ("ContainerSize",),               13, False),
    ("Container Type",   ("ContainerType",),               13, False),
    ("Transaction Type", ("_TxnType",),                     16, False),
    ("Container Status", ("ContainerStatus",),             15, False),
    ("Mode",             ("Mode",),                         8, False),
    ("Shipping Line",    ("ShippingLine",),                22, False),
    ("Location",         ("ContainerLocation",),           16, False),
    ("Yard Name",        ("_YardName",),                    12, False),
    ("Gate In Date",     ("GateInDate",),                  20, True),
    ("Stuffing Date",    ("StuffingDate",),                20, True),
    ("Destuffing Date",  ("DestuffingDate",),              20, True),
    ("Transaction Date", ("LastShiftDate",),               20, True),
    ("Day TAT",          ("GateInTAT",),                   11, False),
    ("Hr TAT",           ("GateInTATHr",),                  9, False),
    ("Equipment Name",   ("EquipmentName",),               16, False),
]
_DT_FORMAT = "dd-mm-yyyy hh:mm:ss"


def _derive(row: Dict[str, Any]) -> Dict[str, Any]:
    """
    Proc ke raw row se 2 derived columns banata hai (sample Excel jaisa):
      _TxnType  : Process upper; DOMESTIC ho to 'DOMESTIC LADEN' / 'DOMESTIC EMPTY'
      _YardName : Location ka pehla hissa (':' se pehle)  e.g. RAIL:A:55:2 -> RAIL, EMT -> EMT
    """
    proc = str(_get(row, "Process") or "").strip().upper()
    status = str(_get(row, "ContainerStatus") or "").strip().upper()
    if proc == "DOMESTIC" and status in ("LADEN", "EMPTY"):
        txn = f"DOMESTIC {status}"
    else:
        txn = proc
    loc = str(_get(row, "ContainerLocation") or "").strip()
    yard = loc.split(":")[0].strip() if loc else ""
    return {**row, "_TxnType": txn, "_YardName": yard}


def _cell_value(v: Any, is_dt: bool) -> Any:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.replace(tzinfo=None) if is_dt else str(v)
    return v


def build_excel_report(details: List[Dict[str, Any]]) -> bytes:
    wb = Workbook()

    # ── Sirf ek sheet : Container Inventory (GET_CONTAINERLIVESTATUS ka data) ─
    # Summary table sirf mail body me jaati hai, Excel me nahi.
    ws2 = wb.active
    ws2.title = "Container Inventory"
    for i, (h, _, w, _) in enumerate(DETAIL_COLUMNS, start=1):
        c = ws2.cell(row=1, column=i, value=h)
        c.fill, c.font, c.alignment = _GREEN, _WHITE_BOLD, _CENTER
        ws2.column_dimensions[get_column_letter(i)].width = w

    details = [_derive(r) for r in details]
    for ridx, row in enumerate(details, start=2):
        for cidx, (_, names, _, is_dt) in enumerate(DETAIL_COLUMNS, start=1):
            val = _cell_value(_get(row, *names), is_dt)
            c = ws2.cell(row=ridx, column=cidx, value=val)
            if is_dt and isinstance(val, datetime):
                c.number_format = _DT_FORMAT

    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = f"A1:{get_column_letter(len(DETAIL_COLUMNS))}{max(len(details) + 1, 1)}"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ══════════════════════════════════════════════════════════════════════════════
# EMAIL HTML  (green pivot style — sample image jaisa)
# ══════════════════════════════════════════════════════════════════════════════

_G = "#76933c"
_TH = f"background:{_G};color:#ffffff;font-weight:700;padding:6px 14px;border:1px solid #000;text-align:center;font-size:14px;"
_TD = "padding:6px 14px;border:1px solid #000;text-align:center;font-size:14px;color:#000;"


def _blank0(n: int) -> str:
    return str(n) if n else ""


def build_summary_table(summary: List[Dict[str, Any]]) -> str:
    if not summary:
        return "<p style='color:#888;font-style:italic;'>No inventory data available.</p>"

    body = ""
    for d in summary:
        body += (
            f'<tr><td style="{_TD}">{d["label"]}</td>'
            f'<td style="{_TD}">{_blank0(d["n20"])}</td>'
            f'<td style="{_TD}">{_blank0(d["n40"])}</td>'
            f'<td style="{_TD}">{d["total"]}</td></tr>'
        )
    t20 = sum(d["n20"] for d in summary)
    t40 = sum(d["n40"] for d in summary)
    tt  = sum(d["total"] for d in summary)
    tb = _TD + "font-weight:700;"
    body += (
        f'<tr><td style="{tb}">Grand Total</td><td style="{tb}">{t20}</td>'
        f'<td style="{tb}">{t40}</td><td style="{tb}">{tt}</td></tr>'
    )

    return (
        '<table cellpadding="0" cellspacing="0" border="0" '
        'style="border-collapse:collapse;font-family:Calibri,Arial,sans-serif;">'
        f'<tr><th style="{_TH}text-align:left;">Count of Container No</th>'
        f'<th style="{_TH}font-weight:400;" colspan="3">Column Labels</th></tr>'
        f'<tr><th style="{_TH}font-weight:400;">Row Labels</th>'
        f'<th style="{_TH}font-weight:400;">20</th>'
        f'<th style="{_TH}font-weight:400;">40</th>'
        f'<th style="{_TH}font-weight:400;">Grand Total</th></tr>'
        f'{body}</table>'
    )


def build_email_html(summary: List[Dict[str, Any]], title: str, has_attachment: bool) -> str:
    note = ""
    if has_attachment:
        note = (
            '<p style="margin:18px 0 0;font-size:13px;color:#444;">'
            f'📎 Detailed container list attached: <strong>{EXCEL_FILE_NAME}</strong></p>'
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"/><title>{title}</title></head>
<body style="margin:0;padding:20px;background:#ffffff;font-family:Calibri,Arial,sans-serif;">
  <p style="margin:0 0 14px;font-size:15px;font-weight:700;color:#333;">{title}</p>
  {build_summary_table(summary)}
  {note}
  <p style="margin:24px 0 0;color:#888;font-size:12px;">
    This is an automated email generated by the <strong>YMS — Yard Management System</strong>.
    Please do not reply to this email.
  </p>
</body></html>"""


# ══════════════════════════════════════════════════════════════════════════════
# MAIN ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def send_ocr_inventory_report(slot_label: Optional[str] = None) -> bool:
    """
    Data fetch -> Excel -> mail send.
    slot_label : sirf subject/title ke liye, e.g. "08:00 AM" ya "12:05 AM"
    """
    if not OCR_RECIPIENTS:
        logger.error("No recipients. Set OCR_INV_RECIPIENTS (or REPORT_RECIPIENTS) in .env")
        return False
    if not SMTP_USER or not SMTP_PASSWORD:
        logger.error("SMTP credentials missing. Set SMTP_USER and SMTP_PASSWORD in .env")
        return False

    now = datetime.now()
    slot = slot_label or now.strftime("%I:%M %p")
    title = f"OCR INVENTORY 24 HRS REPORT — {now.strftime('%d-%m-%Y')} ({slot})"

    # 1. Data
    summary = _norm_summary(_exec_proc(PROC_PROCESS_SUMMARY))
    details = fetch_all_containers()
    logger.info("OCR inventory: summary rows=%d, containers=%d", len(summary), len(details))

    # 2. Excel (fail hua to bhi mail jayega)
    excel_bytes: Optional[bytes] = None
    try:
        excel_bytes = build_excel_report(details)
        logger.info("Excel built: %s (%d bytes)", EXCEL_FILE_NAME, len(excel_bytes))
    except Exception as exc:
        logger.exception("Excel generation failed — sending mail without attachment: %s", exc)

    # 3. MIME
    msg = MIMEMultipart("mixed")
    msg["Subject"] = title
    msg["From"] = SMTP_USER
    msg["To"] = ", ".join(OCR_RECIPIENTS)
    if OCR_CC:
        msg["Cc"] = ", ".join(OCR_CC)

    plain = (
        f"{title}\n\n"
        + "\n".join(f"{d['label']}: 20ft={d['n20']}, 40ft={d['n40']}, total={d['total']}" for d in summary)
        + f"\n\nTotal containers in Excel: {len(details)}\n"
    )
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(plain, "plain"))
    alt.attach(MIMEText(build_email_html(summary, title, excel_bytes is not None), "html"))
    msg.attach(alt)

    if excel_bytes:
        part = MIMEApplication(
            excel_bytes,
            _subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            Name=EXCEL_FILE_NAME,
        )
        part.add_header("Content-Disposition", "attachment", filename=EXCEL_FILE_NAME)
        msg.attach(part)

    # 4. Send
    try:
        if SMTP_USE_TLS:
            server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=60)
            server.ehlo()
            server.starttls()
            server.ehlo()
        else:
            server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=60)
        server.login(SMTP_USER, SMTP_PASSWORD)
        server.sendmail(SMTP_USER, OCR_RECIPIENTS + OCR_CC, msg.as_string())
        server.quit()
        logger.info("OCR inventory report sent TO: %s", ", ".join(OCR_RECIPIENTS))
        return True
    except smtplib.SMTPAuthenticationError:
        logger.error("SMTP auth failed — Gmail ke liye App Password use karo")
        return False
    except smtplib.SMTPException as exc:
        logger.exception("SMTP error: %s", exc)
        return False
    except Exception as exc:
        logger.exception("Unexpected error sending OCR inventory report: %s", exc)
        return False