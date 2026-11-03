import logging

from connector.paytef_lib import Paytef, sanitize_paytef_payload
from connector.models import ProjectPaytefUser
from padword.commons import get_float
import time


logger = logging.getLogger(__name__)
PAYTEF_TRANSACTION_TIMEOUT_SECONDS = 60

def manage_transaction(project, total, ref, tcod="", op_type="sale"): 
    """Run a Paytef operation and return whether it was approved."""
    return manage_transaction_detail(project, total, ref, tcod, op_type)["state"] == "approved"


def manage_transaction_detail(project, total, ref, tcod="", op_type="sale"):
    """Run a Paytef operation and return its result for reconciliation.

    A timeout is recorded as ``unknown`` so it can be audited and retried.
    """
    #amount = round(get_float(total), 2) * 100
    #amount = (amount * -1) if op_type == "refund" else amount
    amount = total * 100
    #amount = (amount * -1) if op_type == "refund" else amount
    amount = f"{amount:.2f}"
    ppu = ProjectPaytefUser.objects.filter(project_uuid=project.uuid).first()
    pt = Paytef("", "", "", ppu.accessKey, ppu.secretKey, ppu.token)
    if tcod == "":
        tcod = ppu.tcod
    logger.info(
        '[paytef] Starting transaction pinpad=%s reference=%s amount=%s operation=%s',
        tcod, ref, amount, op_type,
    )
    session = pt.transaction_start_query(ppu, tcod, amount, ref, op_type)

    start_time = time.time()  # Guarda el momento de inicio
    timeout = PAYTEF_TRANSACTION_TIMEOUT_SECONDS
    last_response = {}
    while time.time() - start_time < timeout:
        #print("Ejecutando tarea...")  
        time.sleep(1)  # Espera 1 segundo entre iteraciones (opcional)
        #res = pt.transaction_poll_query(ppu.tcod)
        res = pt.transaction_poll_query(tcod)
        if isinstance(res, dict):
            last_response = res
        #print("¡Bucle terminado después de 10 segundos!")
        try:
            #if info["transactionConfirmed"] == "true" and info["transactionStatus"] == "finished" and info["sessionID"] == session:
            info = res["info"]
            result = res["result"]
            if info["transactionStatus"] == "finished":
                approved = (
                    result.get("approved") is True
                    and result.get("failed") is False
                    and info.get("sessionID") == session
                )
                logger.info(
                    '[paytef] Transaction finished pinpad=%s reference=%s session_id=%s approved=%s result=%s',
                    tcod, ref, session, approved, sanitize_paytef_payload(result),
                )
                return {
                    "state": "approved" if approved else "failed",
                    "session_id": session,
                    "info": info,
                    "result": result,
                    "poll_response": res,
                }
        except Exception as e:
            logger.warning(
                '[paytef] Invalid transaction/poll response pinpad=%s reference=%s session_id=%s error=%s response=%s',
                tcod, ref, session, e, sanitize_paytef_payload(res),
            )

    logger.warning(
        '[paytef] Transaction result not confirmed before timeout pinpad=%s reference=%s session_id=%s',
        tcod, ref, session,
    )
    return {
        "state": "unknown",
        "session_id": session,
        "info": {},
        "result": {},
        "poll_response": last_response,
    }

def paytef_scan_band(project, tcod=""): 
    ppu = ProjectPaytefUser.objects.filter(project_uuid=project.uuid).first()
    pt = Paytef("", "", "", ppu.accessKey, ppu.secretKey, ppu.token)
    if tcod == "":
        return ""

    msg = pt.mifare_start_query(ppu, tcod)
    band_code = ""
    start_time = time.time()  # Guarda el momento de inicio
    timeout = 60  # Segundos
    while time.time() - start_time < timeout:
        time.sleep(1)  # Espera 1 segundo entre iteraciones (opcional)
        res = pt.mifare_poll_query(tcod)
        try:
            info = res["info"]
            result = res["result"]
            if info["finished"] == True:
                if result["success"] == True:
                    try:
                        band_code = int(result["cardUID"], 16)
                    except:
                        band_code = ""
                break
        except:
            pass
    return band_code

