# import functools
# import json
# import logging
# import os
# import re
# import smtplib
# import threading
# import time
# from datetime import datetime, timedelta, time as dtime
# from email.mime.multipart import MIMEMultipart
# from email.mime.text import MIMEText
# from html import escape
# from pathlib import Path, PurePosixPath
# from typing import Dict, List, Optional, Tuple
# from urllib.parse import quote

# from fastapi import APIRouter
# from fastapi.responses import FileResponse, JSONResponse

# log = logging.getLogger("stitching")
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
#     for n in names:
#         if os.getenv(n, "").strip():
#             return os.getenv(n, "").strip()
#     return default


# STITCH_ROOT = Path(os.getenv("BASE_DIR", r"D:\Application\eklavya-budget-main\stitching")).resolve()
# PUBLIC_URL = os.getenv("PUBLIC_URL", "http://112.196.90.158:8080").rstrip("/")
# IMAGE_ROUTE = os.getenv("IMAGE_ROUTE", "stitching-images").strip("/")

# SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
# SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
# SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
# APP_PASSWORD = os.getenv("APP_PASSWORD", "").replace(" ", "")
# RECIPIENTS = [r.strip() for r in (os.getenv("RECIPIENTS") or os.getenv("RECIPIENT_EMAIL", "")).split(",")
#               if r.strip()]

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
# # Gates the procedure can return today (it is called once per gate; GateName=NULL gives one survey per
# # container only). After the procedure is extended add the new names in .env: SP_GATES=MAINGATE_IN,MAINGATE_OUT,RAILGATE
# SP_GATES = [g.strip().upper() for g in os.getenv("SP_GATES", "MAINGATE_IN,MAINGATE_OUT").split(",") if g.strip()]

# AUTO_MAIL = _flag("AUTO_MAIL", "0")                              # start the hourly scheduler?
# INTERVAL_MIN = int(os.getenv("INTERVAL_MIN", "60"))
# SETTLE_SECONDS = int(os.getenv("SETTLE_SECONDS", "120"))        # skip rows newer than this (images may still arrive)
# MAIL_MAX_KB = int(os.getenv("MAIL_MAX_KB", "90"))               # Gmail clips mails above ~102 KB
# FIRST_RUN_LOOKBACK_H = 1
# MAX_CATCHUP_H = 24
# MAX_PENDING = 100
# MAX_HOURS = 72

# STATE_FILE = Path(os.getenv("STATE_FILE", HERE / "mailer_state.json"))
# PENDING_FILE = Path(os.getenv("PENDING_FILE", HERE / "mailer_pending.json"))

# GATES = ["MAINGATE_IN", "MAINGATE_OUT", "COMPLEXGATE_WB", "WB_IN", "RAILGATE"]      # = folder names
# GATE_LABEL = {"MAINGATE_IN": "Main Gate In", "MAINGATE_OUT": "Main Gate Out",
#               "COMPLEXGATE_WB": "Complex Gate WB", "WB_IN": "WB In", "RAILGATE": "Rail Gate"}
# IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
# ORDER = ["top", "left", "right", "back", "damage_top", "damage_left", "damage_right", "damage_back"]
# SAFE_NAME = re.compile(r"^[A-Za-z0-9_\-.]+$")
# DATE_RE = re.compile(r"^\d{8}$")


# # ═════════════════════════════════════════════════════════════════════════════
# # Error handling (one JSON format everywhere)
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


# def image_url(gate: str, date: str, container: str, filename: str) -> str:
#     return f"{PUBLIC_URL}/{IMAGE_ROUTE}/{quote(gate)}/{date}/{quote(container)}/{quote(filename)}"


# # ═════════════════════════════════════════════════════════════════════════════
# # Database (stored procedure GET_ESURVEY_DETAIL) + check of the real files on disk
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


# def fetch_survey(from_dt: datetime, to_dt: datetime, gate_name: Optional[str] = None) -> List[dict]:
#     """EXEC GET_ESURVEY_DETAIL PlantID, FromDate, ToDate, ContainerNo, GateName
#     (the procedure adds one day to ToDate itself and filters on GateInDate / GateOutDate)."""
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
#             cur.execute("EXEC GET_ESURVEY_DETAIL ?, ?, ?, ?, ?", (PLANT_ID, from_dt, to_dt, None, gate_name))
#             while cur.description is None:                     # skip result sets without columns
#                 if not cur.nextset():
#                     return []
#             cols = [c[0] for c in cur.description]
#             return [dict(zip(cols, r)) for r in cur.fetchall()]
#     except pyodbc.Error as e:
#         raise ApiError(502, "DB_ERROR", f"Database error: {e}")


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


# def _disk_images(gate: str, day: str, cont: str) -> List[str]:
#     """The procedure builds paths for every image, even missing ones: keep only real files."""
#     try:
#         files = [f.name for f in (STITCH_ROOT / gate / day / cont).iterdir()
#                  if f.is_file() and f.suffix.lower() in IMG_EXT]
#     except OSError:
#         return []
#     return sorted(files, key=_sort_key)


# def scan(start: float, end: float) -> List[dict]:
#     """Containers surveyed in (start, end] according to the database, with the files really on disk."""
#     if not STITCH_ROOT.is_dir():
#         # stop here, otherwise every container would look "without images" and the window would be lost
#         raise ApiError(500, "IMAGE_ROOT_NOT_FOUND", f"Image folder not found: {STITCH_ROOT}")

#     # The procedure filters by gate-in / gate-out DATE and adds one day to ToDate itself, so ToDate = last day.
#     # A day of margin before start; the exact time window is cut below on SurveyTime.
#     first = datetime.fromtimestamp(start).date() - timedelta(days=1)
#     last = datetime.fromtimestamp(end).date()
#     found: Dict[tuple, float] = {}
#     for sp_gate in SP_GATES:
#         data = fetch_survey(datetime.combine(first, dtime.min), datetime.combine(last, dtime.min), sp_gate)
#         log.info("Procedure %s: %d row(s) for %s .. %s", sp_gate, len(data), first, last)
#         for row in data:
#             gate = str(row.get("GateName") or "").strip().upper()
#             cont = str(row.get("ContNo") or "").strip()
#             t = _to_dt(row.get("SurveyTime")) or _to_dt(row.get("DetectedTime"))
#             if gate not in GATES or not cont or not cont.strip("0") or t is None:
#                 continue                                       # unknown gate / placeholder / not surveyed
#             if not start < t.timestamp() <= end:
#                 continue
#             # date FOLDER (YYYYMMDD) comes from the image path the procedure built
#             paths = [v for v in row.values() if isinstance(v, str)
#                      and PurePosixPath(v.strip().replace("\\", "/")).suffix.lower() in IMG_EXT]
#             m = re.search(r"(?<!\d)(\d{8})(?!\d)", paths[0]) if paths else None
#             key = (gate, m.group(1) if m else t.strftime("%Y%m%d"), cont)
#             found[key] = max(found.get(key, 0.0), t.timestamp())

#     rows, no_images = [], []
#     for (gate, day, cont), ts in found.items():
#         names = _disk_images(gate, day, cont)
#         if not names:                                          # nothing to look at -> not mailed
#             no_images.append(cont)
#             continue
#         rows.append({"gate": gate, "date": day, "container": cont, "images": names, "last": ts,
#                      "damage": any(Path(n).stem.lower().startswith("damage") for n in names)})
#     if no_images:
#         log.warning("%d container(s) skipped, no image files in the folder: %s",
#                     len(no_images), ", ".join(no_images[:10]))
#     rows.sort(key=lambda r: (GATES.index(r["gate"]), not r["damage"], r["last"]))   # damage first
#     return rows


# # ═════════════════════════════════════════════════════════════════════════════
# # Mail content (one link per image)
# # ═════════════════════════════════════════════════════════════════════════════
# def _render_block(r: dict) -> str:
#     links = " ".join(
#         f'<a href="{image_url(r["gate"], r["date"], r["container"], n)}" '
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
#     base, per_gate = 4000, 1200
#     chunks, cur, size, seen = [], [], base, set()
#     for r in rows:
#         rb = len(_render_block(r).encode("utf-8"))
#         extra = rb + (0 if r["gate"] in seen else per_gate)
#         if cur and size + extra > max_bytes:
#             chunks.append(cur)
#             cur, size, seen = [], base, set()
#             extra = rb + per_gate
#         cur.append(r)
#         seen.add(r["gate"])
#         size += extra
#     if cur:
#         chunks.append(cur)
#     return chunks


# def _render_mail(chunk, rows, part, parts, start, end) -> Dict[str, str]:
#     n_img = sum(len(r["images"]) for r in rows)
#     n_dmg = sum(r["damage"] for r in rows)
#     subject = (f"[Stitching] {_fmt(end)} - {len(rows)} container(s), {n_img} image(s)"
#                + (f", {n_dmg} damage" if n_dmg else "") + (f" (part {part}/{parts})" if parts > 1 else ""))

#     summary = ""
#     for g in GATES:
#         g_rows = [r for r in rows if r["gate"] == g]
#         if g_rows:
#             g_dmg = sum(r["damage"] for r in g_rows)
#             summary += (f'<tr><td style="padding:5px 10px">{GATE_LABEL[g]}</td>'
#                         f'<td style="padding:5px 10px">{len(g_rows)}</td>'
#                         f'<td style="padding:5px 10px">{sum(len(r["images"]) for r in g_rows)}</td>'
#                         f'<td style="padding:5px 10px;color:{"#b91c1c" if g_dmg else "#9ca3af"}">{g_dmg}</td></tr>')

#     sections = ""
#     for g in GATES:
#         g_rows = [r for r in chunk if r["gate"] == g]
#         if g_rows:
#             sections += (f'<h3 style="margin:22px 0 4px;color:#111827">{GATE_LABEL[g]} '
#                          f'<span style="font-weight:normal;color:#6b7280;font-size:13px">'
#                          f'({len(g_rows)} containers)</span></h3>'
#                          '<div style="border:1px solid #e5e7eb">' + "".join(_render_block(r) for r in g_rows)
#                          + "</div>")

#     part_note = (f'<div style="font-size:12px;margin-top:2px">Part {part} of {parts} '
#                  f'({len(chunk)} of {len(rows)} containers in this mail)</div>' if parts > 1 else "")
#     dmg_note = f' &middot; <b style="color:#b91c1c">{n_dmg} with damage</b>' if n_dmg else ""
#     html = f"""<html><body style="font-family:Arial,sans-serif;color:#374151;max-width:760px">
# <div style="background:#1d4ed8;color:#fff;padding:14px 18px;border-radius:8px">
# <div style="font-size:18px;font-weight:bold">Stitching Images - Hourly Update</div>
# <div style="font-size:12px;opacity:.9">{_fmt(start)} to {_fmt(end)}</div>{part_note}</div>
# <p style="font-size:14px"><b>{len(rows)}</b> containers &middot; <b>{n_img}</b> images{dmg_note}</p>
# <table style="border-collapse:collapse;font-size:13px;border:1px solid #e5e7eb">
# <tr style="background:#f3f4f6;text-align:left"><th style="padding:5px 10px">Gate</th>
# <th style="padding:5px 10px">Containers</th><th style="padding:5px 10px">Images</th>
# <th style="padding:5px 10px">Damage</th></tr>{summary}</table>
# {sections}
# <p style="font-size:11px;color:#9ca3af;margin-top:24px">Auto generated - Stitching Mailer</p>
# </body></html>"""
#     return {"subject": subject, "html": html}


# def build_mails(rows: List[dict], start: float, end: float) -> List[Dict[str, str]]:
#     chunks = _chunk(rows, MAIL_MAX_KB * 1024)
#     return [_render_mail(c, rows, i, len(chunks), start, end) for i, c in enumerate(chunks, 1)]


# # ═════════════════════════════════════════════════════════════════════════════
# # Sending
# # ═════════════════════════════════════════════════════════════════════════════
# def config_problems() -> List[str]:
#     return [n for n, v in (("SENDER_EMAIL", SENDER_EMAIL), ("APP_PASSWORD", APP_PASSWORD),
#                            ("RECIPIENTS", RECIPIENTS)) if not v]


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
#         return sent, "SMTP login failed - check SENDER_EMAIL and the Gmail App Password."
#     except (smtplib.SMTPException, OSError) as e:
#         return sent, f"Mail error: {e}"
#     return sent, None


# def _flush_pending() -> Tuple[int, Optional[str]]:
#     pending = _read_json(PENDING_FILE, [])
#     if not pending:
#         return 0, None
#     return _deliver(pending, on_sent=lambda n: _write_json(PENDING_FILE, pending[n:]))  # drop after success


# def _require_mail_config() -> None:
#     missing = config_problems()
#     if missing:
#         raise ApiError(500, "MAIL_CONFIG_MISSING", "Mail settings missing in .env.", missing=missing)


# # ═════════════════════════════════════════════════════════════════════════════
# # Mail round  (used by the endpoint and by the hourly scheduler)
# # ═════════════════════════════════════════════════════════════════════════════
# _lock = threading.Lock()                                    # only one round at a time


# def run_mail_round(hours: Optional[float] = None, dry_run: bool = False) -> dict:
#     """
#     hours=None  normal: window = since the last run (state saved, unsent mails queued and retried)
#     hours=N     test: last N hours, sent directly, state not touched
#     dry_run     build only, send nothing, save nothing
#     """
#     if hours is not None and not 0 < hours <= MAX_HOURS:
#         raise ApiError(400, "INVALID_HOURS", f"hours must be between 0 and {MAX_HOURS}.")
#     if not _lock.acquire(blocking=False):
#         raise ApiError(409, "MAIL_BUSY", "Another mail round is already running.")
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
#                   "mails_sent": 0, "pending": len(_read_json(PENDING_FILE, []))}
#         log.info("Round %s: %d container(s), %d mail(s)", mode, len(rows), len(mails))

#         if dry_run:
#             return result

#         _require_mail_config()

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
# # Hourly scheduler (background thread)
# # ═════════════════════════════════════════════════════════════════════════════
# _stop = threading.Event()
# _thread: Optional[threading.Thread] = None


# def _loop() -> None:
#     while not _stop.is_set():
#         began = time.monotonic()
#         try:
#             run_mail_round()
#         except ApiError as e:
#             log.error("Scheduled round: [%s] %s", e.code, e.message)
#         except Exception:
#             log.exception("Scheduled round failed")
#         _stop.wait(max(1, INTERVAL_MIN * 60 - (time.monotonic() - began)))


# def start_scheduler(force: bool = False) -> bool:
#     """Start the hourly mail thread. Does nothing unless AUTO_MAIL=1 (or force=True)."""
#     global _thread
#     if not (AUTO_MAIL or force) or (_thread and _thread.is_alive()):
#         return False
#     _stop.clear()
#     _thread = threading.Thread(target=_loop, name="stitching-mailer", daemon=True)
#     _thread.start()
#     log.info("Stitching mailer started, every %d min", INTERVAL_MIN)
#     return True


# def stop_scheduler() -> None:
#     _stop.set()


# # ═════════════════════════════════════════════════════════════════════════════
# # Routes (only the two that are needed)
# # ═════════════════════════════════════════════════════════════════════════════
# stiching_router = APIRouter(tags=["Stitching"])


# @stiching_router.get("/stitching-images/{gate}/{date}/{container}/{filename}", summary="Get one stitching image")
# @handle_errors
# def get_image(gate: str, date: str, container: str, filename: str):
#     if gate not in GATES:
#         raise ApiError(400, "INVALID_GATE", f"gate must be one of: {', '.join(GATES)}.")
#     if not DATE_RE.match(date):
#         raise ApiError(400, "INVALID_DATE", "date must be 8 digits (YYYYMMDD).")
#     if not SAFE_NAME.match(container) or ".." in container:
#         raise ApiError(400, "INVALID_CONTAINER", "container contains invalid characters.")
#     if not SAFE_NAME.match(filename) or ".." in filename or Path(filename).suffix.lower() not in IMG_EXT:
#         raise ApiError(400, "INVALID_FILENAME", "filename must be an image file name.")

#     path = (STITCH_ROOT / gate / date / container / filename).resolve()
#     if STITCH_ROOT not in path.parents or not path.is_file():       # must stay inside the image folder
#         raise ApiError(404, "IMAGE_NOT_FOUND", "Image not found.")
#     return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})


# @stiching_router.post("/stitching/mail/send", summary="Scan and send the mail now")
# @handle_errors
# def send_mail(hours: Optional[float] = None, dry_run: bool = False):
#     return {"success": True, "data": run_mail_round(hours, dry_run)}