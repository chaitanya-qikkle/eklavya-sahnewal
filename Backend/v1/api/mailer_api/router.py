from fastapi import APIRouter
from v1.api.mailer_api.gatein_mailer import gatein_router
from v1.api.mailer_api.wb_mailer import wbin_router
from v1.api.mailer_api.gateout_mailer import gateout_router


mailer_router = APIRouter()

mailer_router.include_router(gatein_router)
mailer_router.include_router(wbin_router)
mailer_router.include_router(gateout_router)



