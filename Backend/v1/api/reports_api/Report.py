from fastapi import APIRouter, HTTPException, Query, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel
from utils.db_utils import SQLManager
from middleware.auth_middleware import get_current_user
from datetime import datetime, timedelta
from pathlib import Path
import traceback
import logging
import logging.handlers
import json
import os
from typing import Optional

# ── Rail-out image root (same stitching folder as rail-in) ────────────────────
import pathlib as _pathlib
RAIL_OUT_IMG_ROOT = _pathlib.Path(os.getenv("RAIL_IN_IMG_ROOT", r"D:\Application\eklavya-budget-main\stitching"))


def _rail_out_img_url(abs_path):
    """Convert absolute Windows disk path → servable API URL.
    Reuses the existing /v1/container/rail-in/img endpoint — same stitching
    folder on disk, no need for a separate endpoint.
    """
    if not abs_path:
        return None

    abs_str = str(abs_path).strip()
    if not abs_str:
        return None

    try:
        rel = _pathlib.PureWindowsPath(abs_str).relative_to(RAIL_OUT_IMG_ROOT)
    except Exception:
        p = abs_str.replace("\\", "/")
        idx = p.lower().find("stitching/")
        if idx != -1:
            rel = _pathlib.PurePosixPath(p[idx + len("stitching/"):])
        else:
            rel = _pathlib.PurePosixPath(p.lstrip("/"))

    rel_slash = str(rel).replace("\\", "/")
    logger.debug("rail-out img: abs=%s  rel=%s", abs_str, rel_slash)
    # Reuse rail-in img endpoint (same physical folder on disk)
    return f"/v1/container/rail-in/img?p={rel_slash}"

logger = logging.getLogger(__name__)
router = APIRouter()

_LOG_DIR = Path(__file__).resolve().parents[3] / "logs"
_LOG_DIR.mkdir(exist_ok=True)


def _make_json_file_logger(name: str, filename: str) -> logging.Logger:
    lgr = logging.getLogger(name)
    lgr.setLevel(logging.INFO)
    lgr.propagate = False
    if not lgr.handlers:
        h = logging.handlers.RotatingFileHandler(
            _LOG_DIR / filename,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        h.setFormatter(logging.Formatter("%(message)s"))
        lgr.addHandler(h)
    return lgr


_log_lock_report = _make_json_file_logger("reports.lock_unlock", "device-lock-unlock-report.log")
_log_raw_data    = _make_json_file_logger("reports.device_raw",  "device-raw-data-report.log")


def _to_proc_datetime(value: Optional[str]) -> Optional[datetime]:
    """Parse common UI date inputs into a datetime object.

    Returns a native datetime (not a formatted string) so pyodbc binds it as
    SQL_TIMESTAMP directly — a string param would be implicitly converted by
    SQL Server using the connection's DATEFORMAT session setting, which on
    this server reads dd/mm as mm/dd and throws error 8114 for day > 12.
    """
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            pass
    return None


def _resolve_eqp_names(db, equipment_names: Optional[str]) -> str:
    """Convert comma-separated device IDs → comma-separated Equipment_Names for SPs."""
    raw_ids = [x.strip() for x in (equipment_names or "").split(",") if x.strip()]
    try:
        if raw_ids:
            placeholders = ",".join(["?"] * len(raw_ids))
            eq_res = db.execute_query(
                f"SELECT Equipment_Name FROM ESS_MST_EQUIPMENT WHERE ISNULL(IsDelete,0)=0 AND DeviceID IN ({placeholders})",
                params=tuple(raw_ids), fetch_all=True,
            )
        else:
            eq_res = db.execute_query(
                "SELECT Equipment_Name FROM ESS_MST_EQUIPMENT WHERE ISNULL(IsDelete,0)=0",
                fetch_all=True,
            )
        eq_data = eq_res.get("data") or []
        if isinstance(eq_data, list) and eq_data and isinstance(eq_data[0], list):
            eq_data = eq_data[0]
        names = list({r.get("Equipment_Name", "") for r in eq_data if r.get("Equipment_Name")})
        return ",".join(names)
    except Exception:
        return ""


def _apply_camera_filenames(rows: list) -> None:
    """Rebuild CameraImage1/2/3 from DeviceID + TransDate.

    GET_DEVICE_LOCK_REPORT's own CameraImage1/2/3 columns don't match the real
    S3 object names — it builds 'GDL11_<DeviceID><ddMMyyHHmm>.jpg', but actual
    uploads are named '<DeviceID>_<ddMMyyyyHHmmss>_cam<N>_<frame>.jpg' (e.g.
    GDL-SNL-KC-04_22082026125102_cam2_2.jpg). DeviceID/TransDate are returned
    correctly by the SP, so rebuild the filenames from those instead of
    trusting the SP's own (wrong) columns. Frame suffix defaults to _1; the
    frontend falls back to _2/_3 since the actual captured frame varies.
    """
    for row in rows:
        device_id  = row.get("DeviceID")
        trans_date = row.get("TransDate")
        if not device_id or not trans_date:
            continue
        dt = trans_date
        if isinstance(dt, str):
            try:
                dt = datetime.strptime(dt[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
        ts = dt.strftime("%d%m%Y%H%M%S")
        for cam in (1, 2, 3):
            key = f"CameraImage{cam}"
            # New images: the SP returns the local "ocr_images\<date>\..." path — keep it.
            if "ocr_images" in str(row.get(key) or ""):
                continue
            row[key] = f"{device_id}_{ts}_cam{cam}_1.jpg"


# @router.get("/reports")
# def get_gate_report(
#     container_no: Optional[str] = Query(None),
#     from_date: Optional[str] = Query(None),
#     to_date: Optional[str] = Query(None),
#     current_user: dict = Depends(get_current_user),
# ):
#     db = SQLManager()
#     try:
#         container_no_param = (container_no or '').strip().upper()

#         from_dt = _to_proc_datetime(from_date)
#         if from_date and from_dt is None:
#             raise HTTPException(status_code=400, detail="Invalid from_date format. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM")
#         to_dt = _to_proc_datetime(to_date)
#         if to_date and to_dt is None:
#             raise HTTPException(status_code=400, detail="Invalid to_date format. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM")

#         plant_id = current_user.get("plant_id", 1)

#         result = db.execute_query(
#             "EXEC dbo.GET_GATEIN_REPORT @fromDate = ?, @toDate = ?, @ContainerNo = ?, @PlantId = ?",
#             (from_dt, to_dt, container_no_param, plant_id),
#             fetch_all=True,
#         )

#         if result.get("status") != "success":
#             raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

#         data = result.get("data") or []
#         if isinstance(data, list) and data and isinstance(data[0], list):
#             data = data[0]

#         logger.info(f"Gate report success: {len(data)} records")
#         return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

#     except HTTPException:
#         raise
#     except Exception as e:
#         logger.error(f"Gate report error: {e}")
#         raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
#     finally:
#         try:
#             db.close_connection()
#         except Exception:
#             pass

@router.get("/reports")
def get_gate_report(
    container_no: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    gate_type: Optional[str] = Query("All", alias="type"),   # ← NEW
    current_user: dict = Depends(get_current_user),
):
    db = SQLManager()
    try:
        container_no_param = (container_no or '').strip().upper()

        from_dt = _to_proc_datetime(from_date)
        if from_date and from_dt is None:
            raise HTTPException(status_code=400, detail="Invalid from_date format. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM")
        to_dt = _to_proc_datetime(to_date)
        if to_date and to_dt is None:
            raise HTTPException(status_code=400, detail="Invalid to_date format. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM")

        # ← NEW
        gate_type_param = (gate_type or "All").strip()
        if gate_type_param not in ("All", "GateIn", "GateOut"):
            raise HTTPException(status_code=400, detail="Invalid type. Use All, GateIn or GateOut")

        plant_id = current_user.get("plant_id", 1)

        result = db.execute_query(
            "EXEC dbo.GET_GATEIN_REPORT @fromDate = ?, @toDate = ?, @ContainerNo = ?, @Type = ?, @PlantId = ?",   # ← @Type added
            (from_dt, to_dt, container_no_param, gate_type_param, plant_id),                                        # ← gate_type_param added
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Gate report success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Gate report error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass

@router.get("/offload-report")
def get_offload_report(
    container_no: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    db = SQLManager()
    try:
        container_no_param = (container_no or '').strip().upper()

        from_dt = _to_proc_datetime(from_date)
        if from_date and from_dt is None:
            raise HTTPException(status_code=400, detail="Invalid from_date format. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM")
        to_dt = _to_proc_datetime(to_date)
        if to_date and to_dt is None:
            raise HTTPException(status_code=400, detail="Invalid to_date format. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM")

        plant_id = current_user.get("plant_id", 1)
        now = datetime.now()
        f_date = from_dt.strftime('%Y-%m-%d %H:%M:%S') if from_dt else (now - timedelta(days=1)).strftime("%Y-%m-%d")
        t_date = to_dt.strftime('%Y-%m-%d %H:%M:%S') if to_dt else now.strftime("%Y-%m-%d")

        result = db.execute_query(
            "EXEC dbo.GET_OFFLOAD_REPORT @fromDate = ?, @toDate = ?, @ContNo = ?, @PlantID = ?",
            (f_date, t_date, container_no_param, plant_id),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Offload report success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Offload report error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/device-transaction-summary")
def get_device_transaction_summary(
    container_no: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    equipment_names: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Lock-key (LK) transaction summary via GET_DEVICE_LOCK_REPORT_SUMMARY."""
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        cont_no  = (container_no or '').strip().upper()

        eqp_no_str = _resolve_eqp_names(db, equipment_names)

        now = datetime.now()
        from_dt = _to_proc_datetime(from_date) or (now - timedelta(days=1))
        to_dt   = _to_proc_datetime(to_date)   or now

        result = db.execute_query(
            "EXEC dbo.GET_DEVICE_LOCK_REPORT_SUMMARY ?, ?, ?, ?, ?",
            params=(cont_no, eqp_no_str, from_dt, to_dt, plant_id),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message") or "Database error")

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Device transaction summary success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Device transaction summary error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/task-allocation-summary")
def get_task_allocation_summary(
    current_user: dict = Depends(get_current_user),
):
    """Yard-wise task allocation counts for today — GET_TASK_ALLOCATION_SUMMARY."""
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        result = db.execute_query(
            "EXEC dbo.GET_TASK_ALLOCATION_SUMMARY ?",
            (plant_id,),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Task allocation summary success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Task allocation summary error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/navision-status")
def get_navision_status(
    navision_type: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Navision sync status per process type — GET_RPT_NAVISION_STATUS.

    @NavisionType='0' (or unset) returns all process types; a specific type
    name filters to that one.
    """
    db = SQLManager()
    try:
        ntype = (navision_type or '0').strip() or '0'
        result = db.execute_query(
            "EXEC dbo.GET_RPT_NAVISION_STATUS ?",
            (ntype,),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Navision status success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Navision status error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/login-history")
def get_login_history(
    user_id: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """User login/logout session history — GET_LOGIN_HISTORY.

    No user_id → today's active sessions only (SP's first branch).
    No dates → SP ignores date range entirely (NULL @FromDate branch).
    """
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        uid = (user_id or '').strip() or '00000000-0000-0000-0000-000000000000'

        f_date = _to_proc_datetime(from_date)
        t_date = _to_proc_datetime(to_date)

        result = db.execute_query(
            "EXEC dbo.GET_LOGIN_HISTORY ?, ?, ?, ?",
            (plant_id, uid, f_date, t_date),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Login history success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Login history error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/inventory-mismatch")
def get_inventory_mismatch(
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """OCR-scanned containers with no matching inventory record — GET_MISMATCH_CONTAINER_HANDLE_DATA."""
    db = SQLManager()
    try:
        now = datetime.now()
        f_date = _to_proc_datetime(from_date) or (now - timedelta(days=15))
        t_date = _to_proc_datetime(to_date) or now

        result = db.execute_query(
            "EXEC dbo.GET_MISMATCH_CONTAINER_HANDLE_DATA ?, ?",
            (f_date, t_date),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Inventory mismatch success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Inventory mismatch error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/rail-journey")
def get_rail_journey(
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Rail journey summary by document — GET_RPT_RAIL_JOURNEY."""
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        f_date = _to_proc_datetime(from_date)
        t_date = _to_proc_datetime(to_date)

        result = db.execute_query(
            "EXEC dbo.GET_RPT_RAIL_JOURNEY ?, ?, ?",
            (plant_id, f_date, t_date),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Rail journey success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Rail journey error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/rail-journey-by-document")
def get_rail_journey_by_document(
    document_no: str = Query(...),
    current_user: dict = Depends(get_current_user),
):
    """Container-level rail journey detail for one or more documents — GET_ALL_JOURNEY_BY_DOCUMENT."""
    db = SQLManager()
    try:
        doc_no = (document_no or '').strip()

        result = db.execute_query(
            "EXEC dbo.GET_ALL_JOURNEY_BY_DOCUMENT ?",
            (doc_no,),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Rail journey by document success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Rail journey by document error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/document-numbers")
def get_document_numbers(
    current_user: dict = Depends(get_current_user),
):
    """Distinct pre-rail-in document numbers from the last 30 days — GET_DOCUMENT_NO."""
    db = SQLManager()
    try:
        result = db.execute_query("EXEC dbo.GET_DOCUMENT_NO", fetch_all=True)

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Document numbers success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Document numbers error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/physical-inventory-log")
def get_physical_inventory_log(
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Physical inventory scan log — GET_PHYSICAL_INVENTORY_LOG.

    No from_date → SP defaults to today's log only (its own ELSE branch).
    """
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        f_date = _to_proc_datetime(from_date)
        t_date = _to_proc_datetime(to_date) or f_date

        result = db.execute_query(
            "EXEC dbo.GET_PHYSICAL_INVENTORY_LOG ?, ?, ?",
            (plant_id, f_date, t_date),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Physical inventory log success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Physical inventory log error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/container-update-history")
def get_container_update_history(
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """User-wise container update counts — GET_CONTAINER_UPDATE_HISTORY.

    No from_date → SP defaults to today's updates only (its own ELSE branch).
    """
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        f_date = _to_proc_datetime(from_date)
        t_date = _to_proc_datetime(to_date) or f_date

        result = db.execute_query(
            "EXEC dbo.GET_CONTAINER_UPDATE_HISTORY ?, ?, ?",
            (plant_id, f_date, t_date),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Container update history success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Container update history error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/month-wise-inventory")
def get_month_wise_inventory(
    report_type: str = Query("MONTH", description="DAY, MONTH, or YEAR"),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Rail-inbound container distribution by location/size, grouped by day/month/year —
    GET_RPT_MONTHWISE_INVENTORY."""
    db = SQLManager()
    try:
        rtype = (report_type or "MONTH").strip().upper()
        if rtype not in ("DAY", "MONTH", "YEAR"):
            raise HTTPException(status_code=400, detail="report_type must be one of DAY, MONTH, YEAR")

        plant_id = current_user.get("plant_id", 1)
        now = datetime.now()
        f_date = _to_proc_datetime(from_date) or (now - timedelta(days=90))
        t_date = _to_proc_datetime(to_date) or now

        result = db.execute_query(
            "EXEC dbo.GET_RPT_MONTHWISE_INVENTORY ?, ?, ?, ?",
            (plant_id, rtype, f_date, t_date),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Month-wise inventory success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Month-wise inventory error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/equipment-accuracy")
def get_equipment_accuracy(
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    equipment_names: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Daily OCR read accuracy per equipment — GET_EQUIPMENT_ACCURACY."""
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        eqp_no_str = _resolve_eqp_names(db, equipment_names)

        now = datetime.now()
        from_dt = _to_proc_datetime(from_date) or (now - timedelta(days=7))
        to_dt   = _to_proc_datetime(to_date)   or now

        result = db.execute_query(
            "EXEC dbo.GET_EQUIPMENT_ACCURACY ?, ?, ?, ?",
            params=(plant_id, eqp_no_str, from_dt, to_dt),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message") or "Database error")

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Equipment accuracy success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Equipment accuracy error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/rail-plan-name-list")
def get_rail_plan_name_list(
    report_type: str = Query("MONTH", description="DAY, MONTH, or YEAR — passed through to the SP, currently unused by its query"),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Rail plan names with latest job-creation date in a range — GET_RPT_RAIL_PLAN_NAME_LIST."""
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        now = datetime.now()
        f_date = _to_proc_datetime(from_date) or (now - timedelta(days=30))
        t_date = _to_proc_datetime(to_date) or now

        result = db.execute_query(
            "EXEC dbo.GET_RPT_RAIL_PLAN_NAME_LIST ?, ?, ?, ?",
            (report_type, f_date, t_date, plant_id),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Rail plan name list success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Rail plan name list error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/actual-vs-proposed-plan")
def get_actual_vs_proposed_plan(
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Completed jobs comparing proposed vs actual container location — GET_ACTUAL_VS_PROPOSED_PLAN."""
    db = SQLManager()
    try:
        now = datetime.now()
        f_date = _to_proc_datetime(from_date) or (now - timedelta(days=7))
        t_date = _to_proc_datetime(to_date) or now

        result = db.execute_query(
            "EXEC dbo.GET_ACTUAL_VS_PROPOSED_PLAN ?, ?",
            (f_date, t_date),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Actual vs proposed plan success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Actual vs proposed plan error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/rail-in-report")
def get_rail_in_report(
    container_no: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Pre-rail-in container detail — GET_RPT_EKL_RAIL_IN."""
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)
        cont_no  = (container_no or '').strip().upper()

        f_date = _to_proc_datetime(from_date)
        t_date = _to_proc_datetime(to_date)
        if not cont_no and not f_date:
            now = datetime.now()
            f_date = now - timedelta(days=1)
            t_date = now

        result = db.execute_query(
            "EXEC dbo.GET_RPT_EKL_RAIL_IN ?, ?, ?, ?",
            (f_date, t_date, cont_no, plant_id),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Rail in report success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Rail in report error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/rail-out-report")
def get_rail_out_report(
    container_no: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Rail-out container detail — GET_RPT_RAIL_OUT."""

    db = SQLManager()

    try:
        cont_no = (container_no or '').strip().upper()

        f_date = _to_proc_datetime(from_date)
        t_date = _to_proc_datetime(to_date)

        # Default: Last 24 hours
        if not cont_no and not f_date:
            now = datetime.now()
            f_date = now - timedelta(days=1)
            t_date = now

        # Execute Stored Procedure
        result = db.execute_query(
            "EXEC dbo.GET_RPT_RAIL_OUT ?, ?, ?",
            (f_date, t_date, cont_no),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(
                status_code=500,
                detail=result.get("message", "Database error")
            )

        data = result.get("data") or []

        # Handle multiple result-set structure
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        # Convert absolute disk paths → servable API URLs (same as rail-in)
        for row in data:
            row["Camera1ImagePath"] = _rail_out_img_url(row.get("Camera1ImagePath"))
            row["Camera2ImagePath"] = _rail_out_img_url(row.get("Camera2ImagePath"))

        logger.info(
            f"Rail out report success: {len(data)} records"
        )

        return {
            "status": "success",
            "message": f"Found {len(data)} record(s).",
            "total_records": len(data),
            "data": data
        }

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Rail out report error: {e}")

        raise HTTPException(
            status_code=500,
            detail=f"Internal server error: {str(e)}"
        )

    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/mismatch-handling")
def get_mismatch_handling(
    current_user: dict = Depends(get_current_user),
):
    """Navision vs Eklavya inventory reconciliation — GET_RPT_INVENTORY_MISSMATCH."""
    db = SQLManager()
    try:
        result = db.execute_query(
            "EXEC dbo.GET_RPT_INVENTORY_MISSMATCH",
            (),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Mismatch handling success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Mismatch handling error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/count-with-moves")
def get_count_with_moves(
    current_user: dict = Depends(get_current_user),
):
    """In-yard non-empty containers ranked by move count — GET_COUNT_WITH_MOVES takes no params."""
    db = SQLManager()
    try:
        result = db.execute_query("EXEC dbo.GET_COUNT_WITH_MOVES", fetch_all=True)

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        # GET_COUNT_WITH_MOVES doesn't return ContainerSize — fetch it separately from the
        # same table/filter so the frontend can bucket 20ft vs 40ft in the moves histogram.
        size_result = db.execute_query(
            """
            SELECT ContNo, LEFT(ContainerSize, 2) AS SizeCode
            FROM EKL_TRN_INVENTORY
            WHERE GateOutDate IS NULL AND ContainerStatus <> 'EMPTY' AND Process <> 'EMPTY' AND LEN(ContNo) = 11
            """,
            fetch_all=True,
        )
        size_rows = size_result.get("data") or []
        if isinstance(size_rows, list) and size_rows and isinstance(size_rows[0], list):
            size_rows = size_rows[0]
        size_map = {r.get("ContNo"): r.get("SizeCode") for r in size_rows}
        for row in data:
            row["ContSize"] = size_map.get(row.get("ContNo"))

        logger.info(f"Count with moves report success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Count with moves report error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/equipment-utilization")
def get_equipment_utilization_report(
    from_date: Optional[str] = Query(None),
    to_date:   Optional[str] = Query(None),
    equipment_names: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)

        now = datetime.now()
        from_dt = _to_proc_datetime(from_date) or (now - timedelta(days=1))
        to_dt   = _to_proc_datetime(to_date)   or now

        eqp_no = _resolve_eqp_names(db, equipment_names)

        result = db.execute_query(
            "EXEC dbo.GET_EQPIMENTUTLIZATION_REPORT @fromDate = ?, @toDate = ?, @Eqp = ?, @PlantID = ?",
            params=(from_dt, to_dt, eqp_no, plant_id),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message", "Database error"))

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        logger.info(f"Equipment utilization report success: {len(data)} records")
        return {"status": "success", "message": f"Found {len(data)} record(s).", "total_records": len(data), "data": data}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Equipment utilization report error: {e}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/service-dashboard")
def get_service_dashboard(
    from_date: Optional[str] = Query(None),
    to_date:   Optional[str] = Query(None),
    equipment_names: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Combined service dashboard: stats calculated from GET_DEVICE_LOCK_REPORT rows."""
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)

        eqp_no = _resolve_eqp_names(db, equipment_names)

        now = datetime.now()
        from_dt = _to_proc_datetime(from_date) or (now - timedelta(days=1))
        to_dt   = _to_proc_datetime(to_date)   or now

        # All transactions via GET_DEVICE_LOCK_REPORT with Type='All'
        result = db.execute_query(
            "EXEC GET_DEVICE_LOCK_REPORT ?, ?, ?, ?, ?, ?",
            params=('All', eqp_no, from_dt, to_dt, plant_id, ''),
            fetch_all=True,
        )
        all_data = (result.get("data") or [])
        if isinstance(all_data, list) and all_data and isinstance(all_data[0], list):
            all_data = all_data[0]
        _apply_camera_filenames(all_data)

        # Calculate stats from rows
        total = len(all_data)
        non_missing = 0
        for row in all_data:
            cont = str(row.get("ContNo") or row.get("RFIDDATA") or "").strip().split(" ")[0]
            if cont and cont.replace("0", "") != "":
                non_missing += 1
        missing = total - non_missing
        accuracy = round((non_missing / total) * 100, 1) if total > 0 else 0.0

        stats = {
            "TotalCount": total,
            "NonMissing": non_missing,
            "Missing": missing,
            "OcrAccuracy": accuracy,
        }

        return {
            "status": "success",
            "stats": stats,
            "total_records": total,
            "data": all_data,
        }
    except Exception as e:
        logger.error(f"Service dashboard error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        try: db.close_connection()
        except Exception: pass


@router.get("/device-lock-report")
def get_device_lock_report(
    from_date: Optional[str] = Query(None, description="From Date (YYYY-MM-DD or datetime-local)"),
    to_date: Optional[str] = Query(None, description="To Date (YYYY-MM-DD or datetime-local)"),
    equipment_names: Optional[str] = Query(None, description="Comma-separated device IDs"),
    report_type: Optional[str] = Query("All", description="Missing / Non Missing / All"),
    location: Optional[str] = Query("", description="Location filter (Import/Export/All)"),
    current_user: dict = Depends(get_current_user)
):
    """Device lock report via GET_DEVICE_LOCK_REPORT stored procedure."""
    db = SQLManager()
    try:
        plant_id = current_user.get("plant_id", 1)

        # Resolve device IDs → Equipment_Names for the SP
        eqp_no_str = _resolve_eqp_names(db, equipment_names)

        now = datetime.now()
        from_dt = _to_proc_datetime(from_date) or (now - timedelta(days=1))
        to_dt   = _to_proc_datetime(to_date)   or now

        rtype   = (report_type or "All").strip()
        loc_val = (location or "").strip()
        if loc_val.lower() == "all":
            loc_val = ""

        result = db.execute_query(
            "EXEC GET_DEVICE_LOCK_REPORT ?, ?, ?, ?, ?, ?",
            params=(rtype, eqp_no_str, from_dt, to_dt, plant_id, loc_val),
            fetch_all=True,
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message") or "Database error")

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]
        _apply_camera_filenames(data)

        try:
            _log_lock_report.info(json.dumps({
                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "request": {"from_date": from_date, "to_date": to_date, "equipment_names": equipment_names, "report_type": report_type},
                "total_records": len(data),
            }, ensure_ascii=True, default=str))
        except Exception as _le:
            logger.warning("lock-report log write failed: %s", _le)

        return {
            "status": "success",
            "message": f"Data fetched successfully. Found {len(data)} record(s).",
            "total_records": len(data),
            "data": data,
        }

    except HTTPException:
        raise
    except Exception as e:
        error_detail = str(e)
        logger.error(f"Device lock report error: {error_detail}\n{traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {error_detail}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/device-raw-data")
def get_device_raw_data(
    machine: Optional[str] = Query(None, description="KalmarNo / Equipment Name"),
    from_date: Optional[str] = Query(None, description="From Date (datetime-local or YYYY-MM-DD HH:MM:SS)"),
    to_date: Optional[str] = Query(None, description="To Date (datetime-local or YYYY-MM-DD HH:MM:SS)"),
    current_user: dict = Depends(get_current_user)
):
    db = SQLManager()
    try:
        def _to_dt(val):
            if not val: return None
            raw = str(val).strip()
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
                try: return datetime.strptime(raw, fmt)
                except ValueError: pass
            return None

        from_dt = _to_dt(from_date) or datetime(1900, 1, 1)
        to_dt   = _to_dt(to_date)   or datetime(2099, 12, 31, 23, 59, 59)
        plant_id = current_user.get("plant_id", 1)

        # `machine` is sourced from the raw KalmarNo dropdown (EKL_TRN_EKDEVICEDATA.KalmarNo),
        # which doesn't reliably match ESS_MST_EQUIPMENT.Equipment_Name/DeviceID — resolving it
        # through the equipment master rewrites a valid KalmarNo into a name the raw table
        # doesn't recognize, silently zeroing out the SP results. Use it as-is.
        kalmar_no = (machine or "").strip()

        if not kalmar_no:
            # The SP filters via `KalmarNo IN (SELECT VALUE FROM Split_String(@KalmarNo, ','))`.
            # Split_String('') yields a single empty-string row, so an empty filter matches
            # nothing — "All Machines" must be expanded to the full known KalmarNo list.
            try:
                list_res = db.execute_query(
                    "SELECT DISTINCT KalmarNo FROM EKL_TRN_EKDEVICEDATA "
                    "WHERE KalmarNo IS NOT NULL AND LTRIM(RTRIM(KalmarNo)) <> ''",
                    fetch_all=True,
                )
                list_data = list_res.get("data") or []
                if isinstance(list_data, list) and list_data and isinstance(list_data[0], list):
                    list_data = list_data[0]
                kalmar_no = ",".join(row.get("KalmarNo") for row in list_data if row.get("KalmarNo"))
            except Exception:
                pass

        result = db.execute_query(
            "EXEC dbo.GET_RPT_RAW_DEVICE_DATA ?, ?, ?, ?",
            params=(plant_id, from_dt, to_dt, kalmar_no or ""),
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message") or "Database error")

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        # Frontend table expects UPPER_SNAKE keys; the SP returns raw column names
        # (PacketID, GPSFix, KalmarNo, Date_Time, Latitude, ...) which don't match by
        # case/spelling, so every field except RFIDDATA rendered blank and the packet-ID
        # filter (Number(row.PACKET_ID)) always produced NaN, hiding all rows.
        data = [
            {
                "PACKET_ID":      row.get("PacketID"),
                "GPS_FIX":        row.get("GPSFix"),
                "DEVICE_IMEI":    row.get("DeviceIMEI"),
                "Equipment_Name": row.get("KalmarNo"),
                "KALMAR_NO":      row.get("KalmarNo"),
                "DATE_TIME":      row.get("Date_Time"),
                "LATITUDE":       row.get("Latitude"),
                "LONGITUDE":      row.get("Longitude"),
                "ANALOG1":        row.get("Analog1"),
                "RFIDDATA":       row.get("RFIDDATA"),
            }
            for row in data
        ]
        try:
            _log_raw_data.info(json.dumps({
                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "request": {"machine": machine, "from_date": from_date, "to_date": to_date},
                "total_records": len(data),
                "data": data,
            }, ensure_ascii=True, default=str))
        except Exception as _le:
            logger.warning("device-raw-data log write failed: %s", _le)
        return {
            "status": "success",
            "message": f"Data fetched successfully. Found {len(data)} record(s).",
            "total_records": len(data),
            "data": data,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Device raw data report error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass


@router.get("/trailer-report")
def get_trailer_report(
    trailer_no: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date:   Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    db = SQLManager()
    try:
        def _to_dt(val):
            if not val: return None
            raw = str(val).strip()
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try: return datetime.strptime(raw, fmt)
                except ValueError: pass
            return None

        trailer  = (trailer_no or '').strip().upper()
        from_dt  = _to_dt(from_date)
        to_dt    = _to_dt(to_date)
        plant_id = current_user.get("plant_id", 1)

        result = db.execute_query(
            "EXEC dbo.GET_TRAILER_REPORT ?, ?, ?, ?",
            params=(
                from_dt,
                to_dt,
                trailer,
                plant_id,
            ),
        )

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message") or "Database error")

        data = result.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], list):
            data = data[0]

        return {
            "status": "success",
            "message": f"Found {len(data)} record(s).",
            "total_records": len(data),
            "data": data,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Trailer report error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try: db.close_connection()
        except Exception: pass


class UpdateDeviceContainerRequest(BaseModel):
    eqp_trans_id: int
    cont_no: str

@router.post("/update-device-container")
def update_device_container(
    request: UpdateDeviceContainerRequest,
    current_user: dict = Depends(get_current_user)
):
    db = SQLManager()
    try:
        query = "EXEC [dbo].[UPD_DEVICEDATADETAIL_CONTNO_BY_IMG] ?, ?, ?, ?"
        params = (
            current_user.get("plant_id", 1),
            request.eqp_trans_id,
            request.cont_no,
            current_user.get("user_id", 1)
        )
        result = db.execute_query(query, params, commit=True)

        if result.get("status") != "success":
            raise HTTPException(status_code=500, detail=result.get("message") or "Database error")

        data = result.get("data", [])
        is_success = False
        if data and isinstance(data, list) and len(data) > 0:
            is_success = data[0].get("Result", data[0].get("RESULT", 0)) == 1

        if not is_success:
            raise HTTPException(status_code=400, detail="Failed to update container")

        return {
            "status": "success",
            "message": "Container updated successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Update device container error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")
    finally:
        try:
            db.close_connection()
        except Exception:
            pass
            
@router.get("/container-agent-details")
def get_container_agent_details(
    plant_id: int,
    current_user: dict = Depends(get_current_user)
):
    db = SQLManager()
    try:
        # plant_id int hai (FastAPI validate karta hai), aur int() bhi laga hai
        query = f"EXEC [dbo].[GET_DASHBOARD_CONTAINERAGEING_DETAILS] @PlantID = {int(plant_id)}"

        result = db.execute_query(query, commit=False)

        if result.get("status") != "success":
            raise HTTPException(
                status_code=500,
                detail=result.get("message") or "Database error"
            )

        return {
            "status": "success",
            "message": "Container ageing details fetched successfully",
            "data": result.get("data", [])
        }

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Get container agent details error: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Internal server error: {str(e)}"
        )

    finally:
        try:
            db.close_connection()
        except Exception:
            pass