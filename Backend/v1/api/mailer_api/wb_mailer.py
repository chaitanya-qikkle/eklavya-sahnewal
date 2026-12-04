# import functools
# import json
# import logging
# import os
# import re
# import smtplib
# import threading
# import time
# from datetime import datetime, time as dtime
# from email.mime.multipart import MIMEMultipart
# from email.mime.text import MIMEText
# from html import escape
# from pathlib import Path, PurePosixPath
# from typing import Dict, List, Optional, Tuple
# from urllib.parse import quote

# from fastapi import APIRouter
# from fastapi.responses import JSONResponse

# log = logging.getLogger("stitching.wbin")
# HERE = Path(__file__).resolve().parent


# # ═════════════════════════════════════════════════════════════════════════════
# # Configuration  (.env next to this file; real environment variables win)
# # ═════════════════════════════════════════════════════════════════════════════
# def _load_env(path: Path) -> None:
#     if not path.exists():
#         return
#     for line in path.read_text(encoding="utf-8-sig").splitlines():
#         line = line.strip()
#         if line and not line.startswith("#") and "=" in line:
#             k, v = line.split("=", 1)
#             os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# _load_env(HERE / ".env")


# def _flag(name: str, default: str = "0") -> bool:
#     return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "y")


# def _env(*names: str, default: str = "") -> str:
#     """First of these .env keys that is not empty."""
#     for n in names:
#         if os.getenv(n, "").strip():
#             return os.getenv(n, "").strip()
#     return default


# GATE = "WB_IN"                                                   # = folder name
# STITCH_ROOT = Path(_env("BASE_DIR", "STITCHING_DIR", default=r"D:\Application\eklavya-budget-main\stitching")).resolve()
# PUBLIC_URL = os.getenv("PUBLIC_URL", "http://112.196.90.158:8080").rstrip("/")
# IMAGE_ROUTE = os.getenv("IMAGE_ROUTE", "v1/mailer/stitching-images").strip("/")

# SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
# SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
# SENDER_EMAIL = _env("WBIN_SENDER_EMAIL", "SENDER_EMAIL")
# APP_PASSWORD = _env("WBIN_APP_PASSWORD", "APP_PASSWORD").replace(" ", "")
# RECIPIENTS = [r.strip() for r in _env("WBIN_RECIPIENTS", "RECIPIENTS", "RECIPIENT_EMAIL").split(",") if r.strip()]

# # Database: either DB_CONN_STR, or DB_SERVER + DB_DATABASE + DB_USERNAME + DB_PASSWORD
# DB_CONN_STR = os.getenv("DB_CONN_STR", "")
# DB_DRIVER = _env("DB_DRIVER", default="ODBC Driver 17 for SQL Server")
# DB_SERVER = _env("DB_SERVER")
# DB_NAME = _env("DB_DATABASE", "DB_NAME")
# DB_USER = _env("DB_USERNAME", "DB_USER")
# DB_PASSWORD = os.getenv("DB_PASSWORD", "")
# DB_ENCRYPT = "yes" if _flag("DB_ENCRYPT") else "no"
# DB_TRUST_CERT = "no" if os.getenv("DB_TRUST_SERVER_CERTIFICATE", "yes").strip().lower() in ("0", "false", "no") else "yes"
# PLANT_ID = int(os.getenv("PLANT_ID", "0"))                       # 0 = all plants

# SETTLE_SECONDS = int(os.getenv("SETTLE_SECONDS", "120"))        # skip rows newer than this (images may still arrive)
# MAIL_MAX_KB = int(os.getenv("MAIL_MAX_KB", "90"))               # Gmail clips mails above ~102 KB
# FIRST_RUN_LOOKBACK_H = 1
# MAX_CATCHUP_H = 24
# MAX_PENDING = 100
# MAX_HOURS = 72

# STATE_FILE = Path(os.getenv("WBIN_STATE_FILE", HERE / "wbin_state.json"))
# PENDING_FILE = Path(os.getenv("WBIN_PENDING_FILE", HERE / "wbin_pending.json"))

# IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
# ORDER = ["top", "left", "right", "back", "damage_top", "damage_left", "damage_right", "damage_back"]


# # ═════════════════════════════════════════════════════════════════════════════
# # Error handling (same JSON format as mailer.py)
# # ═════════════════════════════════════════════════════════════════════════════
# class ApiError(Exception):
#     def __init__(self, status: int, code: str, message: str, **extra):
#         super().__init__(message)
#         self.status, self.code, self.message, self.extra = status, code, message, extra


# def fail(status: int, code: str, message: str, **extra) -> JSONResponse:
#     return JSONResponse(status_code=status,
#                         content={"success": False, "error": {"code": code, "message": message, **extra}})


# def handle_errors(fn):
#     """Turn ApiError / unexpected exceptions into the standard JSON error."""
#     @functools.wraps(fn)
#     def wrapper(*args, **kwargs):
#         try:
#             return fn(*args, **kwargs)
#         except ApiError as e:
#             return fail(e.status, e.code, e.message, **e.extra)
#         except Exception:
#             log.exception("Unhandled error in %s", fn.__name__)
#             return fail(500, "INTERNAL_ERROR", "Unexpected server error. Check the server log.")
#     return wrapper


# # ═════════════════════════════════════════════════════════════════════════════
# # Helpers
# # ═════════════════════════════════════════════════════════════════════════════
# def _read_json(path: Path, default):
#     try:
#         return json.loads(path.read_text(encoding="utf-8"))
#     except (OSError, ValueError):
#         return default


# def _write_json(path: Path, data) -> None:
#     tmp = path.with_suffix(".tmp")
#     tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
#     tmp.replace(path)                                       # atomic: no half-written file


# def _fmt(ts: float, pattern: str = "%d-%m-%Y %H:%M") -> str:
#     return datetime.fromtimestamp(ts).strftime(pattern)


# def _iso(ts: float) -> str:
#     return datetime.fromtimestamp(ts).isoformat(timespec="seconds")


# def image_url(date: str, container: str, filename: str) -> str:
#     return f"{PUBLIC_URL}/{IMAGE_ROUTE}/{GATE}/{date}/{quote(container)}/{quote(filename)}"


# # ═════════════════════════════════════════════════════════════════════════════
# # Database (stored procedure GET_ESURVEY_WBIN_DETAIL) + check of the real files on disk
# # ═════════════════════════════════════════════════════════════════════════════
# def _db_problems() -> List[str]:
#     if DB_CONN_STR:
#         return []
#     return [n for n, v in (("DB_SERVER", DB_SERVER), ("DB_DATABASE", DB_NAME),
#                            ("DB_USERNAME", DB_USER), ("DB_PASSWORD", DB_PASSWORD)) if not v]


# def _conn_str() -> str:
#     if DB_CONN_STR:
#         return DB_CONN_STR
#     return (f"DRIVER={{{DB_DRIVER}}};SERVER={DB_SERVER};DATABASE={DB_NAME};UID={DB_USER};PWD={DB_PASSWORD};"
#             f"Encrypt={DB_ENCRYPT};TrustServerCertificate={DB_TRUST_CERT}")


# def _run(sql: str, params: tuple) -> List[dict]:
#     """Run the procedure and return its first result set as a list of dicts."""
#     problems = _db_problems()
#     if problems:
#         raise ApiError(500, "DB_CONFIG_MISSING", "Database settings missing in .env.", missing=problems)
#     try:
#         import pyodbc                                          # pip install pyodbc
#     except ImportError:
#         raise ApiError(500, "DB_DRIVER_MISSING", "pyodbc is not installed (pip install pyodbc).")
#     try:
#         with pyodbc.connect(_conn_str(), timeout=30) as conn:
#             cur = conn.cursor()
#             cur.execute(sql, params)
#             while cur.description is None:                     # skip result sets without columns
#                 if not cur.nextset():
#                     return []
#             cols = [c[0] for c in cur.description]
#             return [dict(zip(cols, r)) for r in cur.fetchall()]
#     except pyodbc.Error as e:
#         raise ApiError(502, "DB_ERROR", f"Database error: {e}")


# def fetch_wbin(from_dt: datetime, to_dt: datetime) -> List[dict]:
#     """EXEC GET_ESURVEY_WBIN_DETAIL PlantID, FromDate, ToDate, ContainerNo
#     (filters on SurveyTime >= FromDate and < ToDate + 1 day)."""
#     return _run("EXEC GET_ESURVEY_WBIN_DETAIL ?, ?, ?, ?", (PLANT_ID, from_dt, to_dt, None))


# def _to_dt(v) -> Optional[datetime]:
#     if isinstance(v, datetime):
#         return v
#     if isinstance(v, str) and v:
#         try:
#             return datetime.fromisoformat(v)
#         except ValueError:
#             return None
#     return None


# def _sort_key(name: str):
#     stem = Path(name).stem.lower()
#     return ORDER.index(stem) if stem in ORDER else 99, name.lower()


# def _disk_images(day: str, cont: str) -> List[str]:
#     """The procedure builds paths for every image, even missing ones: keep only real files."""
#     try:
#         files = [f.name for f in (STITCH_ROOT / GATE / day / cont).iterdir()
#                  if f.is_file() and f.suffix.lower() in IMG_EXT]
#     except OSError:
#         return []
#     return sorted(files, key=_sort_key)


# def scan(start: float, end: float) -> List[dict]:
#     """Containers surveyed at WB_IN in (start, end], with the image files really on disk."""
#     if not STITCH_ROOT.is_dir():
#         # stop here, otherwise every container would look "without images" and the window would be lost
#         raise ApiError(500, "IMAGE_ROOT_NOT_FOUND", f"Image folder not found: {STITCH_ROOT}")

#     # FromDate keeps its time; the procedure adds one day to ToDate, so ToDate = last day. Exact cut below.
#     data = fetch_wbin(datetime.fromtimestamp(start), datetime.combine(datetime.fromtimestamp(end).date(), dtime.min))
#     log.info("Procedure WB_IN: %d row(s)", len(data))

#     found: Dict[tuple, float] = {}
#     for row in data:
#         cont = str(row.get("ContNo") or "").strip()
#         t = _to_dt(row.get("SurveyTime")) or _to_dt(row.get("DetectedTime"))
#         if not cont or not cont.strip("0") or t is None:
#             continue                                           # placeholder / not surveyed
#         if not start < t.timestamp() <= end:
#             continue
#         # date FOLDER (YYYYMMDD) comes from the image path the procedure built
#         paths = [v for v in row.values() if isinstance(v, str)
#                  and PurePosixPath(v.strip().replace("\\", "/")).suffix.lower() in IMG_EXT]
#         m = re.search(r"(?<!\d)(\d{8})(?!\d)", paths[0]) if paths else None
#         key = (m.group(1) if m else t.strftime("%Y%m%d"), cont)
#         found[key] = max(found.get(key, 0.0), t.timestamp())

#     rows, no_images = [], []
#     for (day, cont), ts in found.items():
#         names = _disk_images(day, cont)
#         if not names:                                          # nothing to look at -> not mailed
#             no_images.append(cont)
#             continue
#         rows.append({"date": day, "container": cont, "images": names, "last": ts,
#                      "damage": any(Path(n).stem.lower().startswith("damage") for n in names)})
#     if no_images:
#         log.warning("%d container(s) skipped, no image files in the folder: %s",
#                     len(no_images), ", ".join(no_images[:10]))
#     rows.sort(key=lambda r: (not r["damage"], r["last"]))      # damage first, then oldest to newest
#     return rows


# # ═════════════════════════════════════════════════════════════════════════════
# # Mail content (one link per image)
# # ═════════════════════════════════════════════════════════════════════════════
# def _render_block(r: dict) -> str:
#     links = " ".join(
#         f'<a href="{image_url(r["date"], r["container"], n)}" '
#         'style="display:inline-block;margin:2px 4px 2px 0;padding:2px 9px;border-radius:10px;'
#         'font-size:12px;text-decoration:none;'
#         f'{"background:#fee2e2;color:#b91c1c" if Path(n).stem.lower().startswith("damage") else "background:#e0e7ff;color:#3730a3"}">'
#         f'{escape(Path(n).stem.replace("_", " "))}</a>' for n in r["images"])
#     badge = ' <span style="color:#b91c1c;font-size:12px">&#9888; DAMAGE</span>' if r["damage"] else ""
#     return ('<div style="padding:8px 10px;border-top:1px solid #e5e7eb">'
#             f'<b style="font-size:13px">{escape(r["container"])}</b>{badge} '
#             f'<span style="color:#6b7280;font-size:12px">&middot; {_fmt(r["last"], "%d-%m %H:%M")}</span>'
#             f'<div>{links}</div></div>')


# def _chunk(rows: List[dict], max_bytes: int) -> List[List[dict]]:
#     """Split rows so that every mail stays below max_bytes."""
#     chunks, cur, size = [], [], 4000
#     for r in rows:
#         rb = len(_render_block(r).encode("utf-8"))
#         if cur and size + rb > max_bytes:
#             chunks.append(cur)
#             cur, size = [], 4000
#         cur.append(r)
#         size += rb
#     if cur:
#         chunks.append(cur)
#     return chunks


# def build_mails(rows: List[dict], start: float, end: float) -> List[Dict[str, str]]:
#     chunks = _chunk(rows, MAIL_MAX_KB * 1024)
#     n_img = sum(len(r["images"]) for r in rows)
#     n_dmg = sum(r["damage"] for r in rows)
#     mails = []
#     for i, chunk in enumerate(chunks, 1):
#         parts = len(chunks)
#         subject = (f"[Stitching WB_IN] {_fmt(end)} - {len(rows)} container(s), {n_img} image(s)"
#                    + (f", {n_dmg} damage" if n_dmg else "") + (f" (part {i}/{parts})" if parts > 1 else ""))
#         part_note = (f'<div style="font-size:12px;margin-top:2px">Part {i} of {parts} '
#                      f'({len(chunk)} of {len(rows)} containers in this mail)</div>' if parts > 1 else "")
#         dmg_note = f' &middot; <b style="color:#b91c1c">{n_dmg} with damage</b>' if n_dmg else ""
#         html = f"""<html><body style="font-family:Arial,sans-serif;color:#374151;max-width:760px">
# <div style="background:#1d4ed8;color:#fff;padding:14px 18px;border-radius:8px">
# <div style="font-size:18px;font-weight:bold">WB In - Stitching Images</div>
# <div style="font-size:12px;opacity:.9">{_fmt(start)} to {_fmt(end)}</div>{part_note}</div>
# <p style="font-size:14px"><b>{len(rows)}</b> containers &middot; <b>{n_img}</b> images{dmg_note}</p>
# <div style="border:1px solid #e5e7eb">{"".join(_render_block(r) for r in chunk)}</div>
# <p style="font-size:11px;color:#9ca3af;margin-top:24px">Auto generated - Stitching WB_IN Mailer</p>
# </body></html>"""
#         mails.append({"subject": subject, "html": html})
#     return mails


# # ═════════════════════════════════════════════════════════════════════════════
# # Sending
# # ═════════════════════════════════════════════════════════════════════════════
# def config_problems() -> List[str]:
#     return [n for n, v in (("SENDER_EMAIL", SENDER_EMAIL), ("APP_PASSWORD", APP_PASSWORD),
#                            ("WBIN_RECIPIENTS / RECIPIENT_EMAIL", RECIPIENTS)) if not v]


# def _deliver(mails: List[Dict[str, str]], on_sent=None) -> Tuple[int, Optional[str]]:
#     """Send mails in order. Returns (number_sent, error_message_or_None)."""
#     sent = 0
#     try:
#         with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=60) as s:
#             s.ehlo()
#             s.starttls()
#             s.ehlo()
#             s.login(SENDER_EMAIL, APP_PASSWORD)
#             for m in mails:
#                 msg = MIMEMultipart("alternative")
#                 msg["From"], msg["To"], msg["Subject"] = SENDER_EMAIL, ", ".join(RECIPIENTS), m["subject"]
#                 msg.attach(MIMEText(m["html"], "html", "utf-8"))
#                 s.sendmail(SENDER_EMAIL, RECIPIENTS, msg.as_string())
#                 sent += 1
#                 log.info("Mail sent: %s", m["subject"])
#                 if on_sent:
#                     on_sent(sent)
#                 time.sleep(1)
#     except smtplib.SMTPAuthenticationError:
#         return sent, "SMTP login failed - check the sender email and the Gmail App Password."
#     except (smtplib.SMTPException, OSError) as e:
#         return sent, f"Mail error: {e}"
#     return sent, None


# def _flush_pending() -> Tuple[int, Optional[str]]:
#     pending = _read_json(PENDING_FILE, [])
#     if not pending:
#         return 0, None
#     return _deliver(pending, on_sent=lambda n: _write_json(PENDING_FILE, pending[n:]))  # drop after success


# # ═════════════════════════════════════════════════════════════════════════════
# # Mail round  (call this from the endpoint or from your scheduler)
# # ═════════════════════════════════════════════════════════════════════════════
# _lock = threading.Lock()                                    # only one round at a time


# def run_wbin_mail_round(hours: Optional[float] = None, dry_run: bool = False) -> dict:
#     """
#     hours=None  normal: window = since the last run (state saved, unsent mails queued and retried)
#     hours=N     test: last N hours, sent directly, state not touched
#     dry_run     build only, send nothing, save nothing
#     """
#     if hours is not None and not 0 < hours <= MAX_HOURS:
#         raise ApiError(400, "INVALID_HOURS", f"hours must be between 0 and {MAX_HOURS}.")
#     if not _lock.acquire(blocking=False):
#         raise ApiError(409, "MAIL_BUSY", "Another WB_IN mail round is already running.")
#     try:
#         end = time.time() - SETTLE_SECONDS                  # newer rows may still be getting images
#         state = _read_json(STATE_FILE, {})
#         if hours:
#             start = end - hours * 3600
#         else:
#             start = max(state.get("last_run_end", end - FIRST_RUN_LOOKBACK_H * 3600),
#                         end - MAX_CATCHUP_H * 3600)

#         rows = scan(start, end)           # on failure: state is NOT moved, window is retried
#         mails = build_mails(rows, start, end) if rows else []
#         mode = "dry_run" if dry_run else ("test" if hours else "normal")
#         result = {"mode": mode, "window": {"from": _iso(start), "to": _iso(end)},
#                   "containers": len(rows), "images": sum(len(r["images"]) for r in rows),
#                   "damage": sum(r["damage"] for r in rows), "mails_built": len(mails),
#                   "mails_sent": 0, "pending": len(_read_json(PENDING_FILE, [])),
#                   "recipients": len(RECIPIENTS)}
#         log.info("WB_IN round %s: %d container(s), %d mail(s)", mode, len(rows), len(mails))

#         if dry_run:
#             return result

#         missing = config_problems()
#         if missing:
#             raise ApiError(500, "MAIL_CONFIG_MISSING", "Mail settings missing in .env.", missing=missing)

#         if hours:                                           # test mode: send directly, no queue, no state
#             sent, err = _deliver(mails)
#             result["mails_sent"] = sent
#             if err:
#                 raise ApiError(502, "MAIL_FAILED", err, sent=sent, built=len(mails))
#             return result

#         # normal mode: queue first (nothing is lost), then move the window, then send
#         if mails:
#             pending = (_read_json(PENDING_FILE, []) + mails)[-MAX_PENDING:]
#             _write_json(PENDING_FILE, pending)
#         state["last_run_end"] = end
#         _write_json(STATE_FILE, state)

#         sent, err = _flush_pending()
#         result["mails_sent"] = sent
#         result["pending"] = len(_read_json(PENDING_FILE, []))
#         if err:
#             raise ApiError(502, "MAIL_FAILED", err, sent=sent, pending=result["pending"])
#         return result
#     finally:
#         _lock.release()


# # ═════════════════════════════════════════════════════════════════════════════
# # Route (include with prefix "/v1/mailer")
# # ═════════════════════════════════════════════════════════════════════════════
# wbin_router = APIRouter(tags=["Stitching WB_IN"])


# @wbin_router.post("/wbin/mail/send", summary="Scan WB_IN and send the mail now")
# @handle_errors
# def send_wbin_mail(hours: Optional[float] = None, dry_run: bool = False):
#     return {"success": True, "data": run_wbin_mail_round(hours, dry_run)}