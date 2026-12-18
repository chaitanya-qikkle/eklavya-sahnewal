"""Reach Stacker container-number OCR — from GDL_RS_OCR_API (root-level
standalone project). Ported into the main backend as a normal APIRouter so it
runs in the same uvicorn process/app instead of a separate service:
YOLO (reach_stacker.pt) crops the container-number plate, a CRNN model
(crnn_044800_loss0.2275.pt) reads the text off the crop.

Frontend contract (unchanged from the original standalone /ocr endpoint):
  POST /ocr  (multipart file upload)
    -> { container_number: str, saved_image: str }
"""
import logging
import os
import re
import traceback
from datetime import datetime, timedelta
from io import BytesIO

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from PIL import Image

from .crnn_rs import process_image

router = APIRouter()
logger = logging.getLogger(__name__)

# Folder to save uploaded images — project root (one level above Backend/),
# same env-var-override convention as STITCHING_DIR/UPLOADS_DIR elsewhere in
# this backend, so it can be repointed per-deployment without a code change.
PROJECT_ROOT = Path(__file__).resolve().parents[4]  # .../Backend/v1/api/ocr_api -> project root
SAVE_FOLDER = Path(os.getenv("OCR_IMAGES_DIR", str(PROJECT_ROOT / "ocr_images")))
SAVE_FOLDER.mkdir(parents=True, exist_ok=True)


# Older images were uploaded to AWS; newer ones are saved locally by POST /ocr.
AWS_IMAGE_BASE = "https://container-datasets.s3.ap-south-1.amazonaws.com/reach-tracker-live-ocr"


def _find_local_image(name: str):
    """Look for `name` in the day folder taken from its ddMMyyyyHHmmss stamp
    (and the next day, for uploads that crossed midnight)."""
    match = re.search(r"_(\d{8})\d{6}_", name)
    if match:
        try:
            day = datetime.strptime(match.group(1), "%d%m%Y")
        except ValueError:
            day = None
        if day:
            for d in (day, day + timedelta(days=1)):
                path = SAVE_FOLDER / d.strftime("%Y-%m-%d") / name
                if path.is_file():
                    return path
    path = SAVE_FOLDER / name
    return path if path.is_file() else None


@router.get("/v1/ocr/image/{name:path}")
def get_ocr_image(name: str):
    """Serve the local image if we have it, otherwise redirect to AWS."""
    # Accepts a bare filename or a stored "ocr_images\\<date>\\<file>" path.
    base = os.path.basename(name.replace("\\", "/")).strip()
    if os.path.splitext(base)[1].lower() not in (".jpg", ".jpeg", ".png"):
        return JSONResponse(status_code=404, content={"error": "not an image"})
    local = _find_local_image(base)
    if local:
        return FileResponse(local)
    return RedirectResponse(f"{AWS_IMAGE_BASE}/{quote(base)}")


@router.post("/ocr")
@router.post("/v1/ocr")  # /v1/* is what IIS already proxies publicly to this backend
async def extract_container_text(file: UploadFile = File(...)):
    try:
        contents = await file.read()
        image = Image.open(BytesIO(contents)).convert("RGB")

        recognized_text = process_image(image)  # e.g. "MSCU1234567"
        if not recognized_text:
            recognized_text = "UNKNOWN"

        recognized_text = "".join(
            c for c in recognized_text if c.isalnum() or c in ("_", "-")
        )

        # Keep the filename that came with the uploaded image (basename only,
        # so a client can't write outside the folder).
        original = os.path.basename((file.filename or "").replace("\\", "/")).strip()
        if not original or original in (".", ".."):
            original = f"{recognized_text}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"

        # Store under ocr_images/<YYYY-MM-DD>/
        day_folder = SAVE_FOLDER / datetime.now().strftime("%Y-%m-%d")
        day_folder.mkdir(parents=True, exist_ok=True)
        save_path = day_folder / original
        if save_path.exists():  # same name uploaded again the same day: don't overwrite
            stem, ext = os.path.splitext(original)
            save_path = day_folder / f"{stem}_{datetime.now().strftime('%H%M%S%f')}{ext}"

        with open(save_path, "wb") as f:
            f.write(contents)

        return JSONResponse(
            content={
                "container_numbers": recognized_text,
                "saved_image": str(save_path),
            },
            status_code=200,
        )
    except Exception as e:
        logger.exception("OCR error")
        return JSONResponse(
            status_code=500,
            content={"error": str(e), "trace": traceback.format_exc()},
        )
