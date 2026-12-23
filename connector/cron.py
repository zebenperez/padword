from django.template.loader import render_to_string
from django.conf import settings
from django.db import router, transaction
from datetime import datetime, timedelta
from requests.exceptions import ConnectionError, HTTPError, Timeout

from connector.avantio_lib import get_booking_list, get_booking_notif, send_link
from connector.avaibook_lib import get_booking_list as avaibook_get_booking_list
from connector.winhotel_lib import get_booking_list as wh_get_booking_list, get_booking_cancelled as wh_get_booking_cancelled
from connector.winhotel_lib import import_item_prices as wh_import_item_prices, get_booking_new_list as wh_get_booking_new_list
from connector.winhotel_lib import get_booking_range_list as wh_get_booking_range_list
from connector.mews_lib import get_booking_list as mews_get_booking_list
from connector.cloudbeds_lib import get_booking_list as cloudbeds_get_booking_list
from connector.octorate_lib import get_booking_list as octorate_get_booking_list
from connector.camera_views import car_plates_csv_cron
from web.models import Project, ProjectLockUser
from web.models_lock import Lock, LockCron
from web.ttlock import TTlockAPIError
from guest.wristband_models import WristbandAccess, WristbandAccessZone
from connector.models import ProjectAvantioUser, ProjectAvaibookUser, ProjectWinhotelUser, ProjectMewsUser, ProjectCloudbedsUser
from connector.models import ProjectOctorateUser
from padword.commons import get_or_none
from padword.email_lib import send_email

import os, subprocess, time


def avantio_booking_schedule(project_uuid):
    #project_uuid = "0fa03300-2646-b206-981b-b078262cacc5"
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "Importación {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        booking_list, err = get_booking_list(project_uuid)
        result += render_to_string('avantio/booking-log.html', {'booking_list': booking_list, "error": err})

        pau = ProjectAvantioUser.objects.filter(project_uuid=project.uuid).first()
        if pau != None and pau.email != "":
            subject = "Importación {} {}".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            send_email(subject, result, settings.EMAIL_FROM_DEFAULT, [pau.email])
            #send_email(subject, result, "no-reply@padword.es", [pau.email])
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def avantio_notification_schedule(project_uuid):
    #project_uuid = "0fa03300-2646-b206-981b-b078262cacc5"
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "Notificaciones {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        booking_list = get_booking_notif(project_uuid)
        result += render_to_string('avantio/booking-log.html', {'booking_list': booking_list})
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def avaibook_booking_schedule(project_uuid):
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "[AVAIBOOK] Importación {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        pau = get_or_none(ProjectAvaibookUser, project_uuid, "project_uuid")
        booking_list = avaibook_get_booking_list(pau)
        result += render_to_string('avaibook/booking-log.html', {'booking_list': booking_list, "error": ""})
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def winhotel_booking_schedule(project_uuid):
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "Importación Winhotel {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        pau = ProjectWinhotelUser.objects.filter(project_uuid=project.uuid).first()
        s_date = datetime.now()
        e_date = s_date + timedelta(days=pau.days)
        #booking_list, err = wh_get_booking_list(pau, s_date.strftime("%Y-%m-%d"), e_date.strftime("%Y-%m-%d"))
        #booking_list, err = wh_get_booking_list(pau, "1")
        #booking_list, err = wh_get_booking_new_list(pau, "1")
        booking_list, err = wh_get_booking_range_list(pau, "1")
        result += render_to_string('winhotel/booking-log.html', {'booking_list': booking_list, "error": err})

        #pau = ProjectWinhotelUser.objects.filter(project_uuid=project.uuid).first()
        #if pau != None and pau.email != "":
        #    subject = "Importación {} {}".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        #    send_email(subject, result, "no-reply@padword.es", [pau.email])
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def winhotel_check_schedule(project_uuid):
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "Chequeo Winhotel {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        pau = ProjectWinhotelUser.objects.filter(project_uuid=project.uuid).first()
        booking_list, err = wh_get_booking_list(pau, "2")
        result += render_to_string('winhotel/booking-log.html', {'booking_list': booking_list, "error": err})

        #pau = ProjectWinhotelUser.objects.filter(project_uuid=project.uuid).first()
        #if pau != None and pau.email != "":
        #    subject = "Importación {} {}".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        #    send_email(subject, result, "no-reply@padword.es", [pau.email])
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def winhotel_price_schedule(project_uuid):
    updated = []
    not_updated = []
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    now = datetime.now()
    result = "Importar precios Winhotel {} {}\n".format(project_name, now.strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        #url = "ftp://L0F98HH:P00IkMMhs!2@51.38.104.89/20231107_Products_07__TPV_HIGO.CSV"
        pau = ProjectWinhotelUser.objects.filter(project_uuid=project.uuid).first()
        fname = "{}_{}".format(now.strftime("%Y%m%d"), pau.ftp_filename)

        url = "{}/{}".format(pau.ftp, fname)
        path = os.path.join(settings.BASE_DIR, "media", "winhotel")
        res = subprocess.run(['wget', '-P', path, url])
        #res = subprocess.run(['wget', '-P', '/srv/dockers/padword/src/padword/media/', url], check=True)
        time.sleep(5)

        file = open(os.path.join(settings.BASE_DIR, "media", "winhotel", fname), 'rb')

        updated, not_updated = wh_import_item_prices(file, project_uuid, pau.update_all_prices)
        result += render_to_string('winhotel/booking-price-log.html', {'updated': updated, "not_updated": not_updated})
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def winhotel_cancel_schedule(project_uuid):
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "Cancelar reservas Winhotel {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        pau = ProjectWinhotelUser.objects.filter(project_uuid=project.uuid).first()
        booking_list, err = wh_get_booking_cancelled(pau, "5")
        result += render_to_string('winhotel/booking-log.html', {'booking_list': booking_list, "error": err})
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def mews_booking_schedule(project_uuid):
    #project_uuid = "0fa03300-2646-b206-981b-b078262cacc5"
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "[MEWS] Importación {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        pmu = get_or_none(ProjectMewsUser, project_uuid, "project_uuid")
        booking_list = mews_get_booking_list(pmu)
        result += render_to_string('mews/booking-log.html', {'booking_list': booking_list, "error": ""})

        pau = ProjectMewsUser.objects.filter(project_uuid=project.uuid).first()
        #if pau != None and pau.email != "":
            #subject = "Importación {} {}".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            #send_email(subject, result, settings.EMAIL_FROM_DEFAULT, [pau.email])
            #send_email(subject, result, "no-reply@padword.es", [pau.email])
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def cloudbeds_booking_schedule(project_uuid):
    #project_uuid = "0fa03300-2646-b206-981b-b078262cacc5"
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "[CLOUDBEDS] Importación {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        pmu = get_or_none(ProjectCloudbedsUser, project_uuid, "project_uuid")
        booking_list = cloudbeds_get_booking_list(pmu)
        result += render_to_string('cloudbeds/booking-log.html', {'booking_list': booking_list, "error": ""})
        pau = ProjectCloudbedsUser.objects.filter(project_uuid=project.uuid).first()
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def octorate_booking_schedule(project_uuid):
    #project_uuid = "0fa03300-2646-b206-981b-b078262cacc5"
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "[OCTORATE] Importación {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------"
    try:
        pou = get_or_none(ProjectOctorateUser, project_uuid, "project_uuid")
        booking_list = octorate_get_booking_list(pou)
        result += render_to_string('octorate/booking-log.html', {'booking_list': booking_list, "error": ""})
        pau = ProjectOctorateUser.objects.filter(project_uuid=project.uuid).first()
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)

def cars_import_schedule(project_uuid):
    #project_uuid = "0fa03300-2646-b206-981b-b078262cacc5"
    project = get_or_none(Project, project_uuid, "uuid")
    project_name = project.name if project != None else "---"
    result = "Cars Importación {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------\n"
    try:
        result += car_plates_csv_cron(project_uuid)
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)


#def avantio_notification_schedule(project_uuid):
#    #project_uuid = "0fa03300-2646-b206-981b-b078262cacc5"
#    project = get_or_none(Project, project_uuid, "uuid")
#    project_name = project.name if project != None else "---"
#    result = "Notificaciones {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
#    result += "-----------------------------------------------------"
#    try:
#        booking_list = get_booking_notif(project_uuid)
#        result += render_to_string('avantio/booking-log.html', {'booking_list': booking_list})
#    except Exception as e:
#        print("\n<br/>Error: {}".format(e))
#    print(result)


def _lock_provider_failure(result):
    if isinstance(result, TTlockAPIError) and type(result.error_code) is int:
        return f"TTLock rechazó la operación (código {result.error_code})."
    if isinstance(result, Timeout):
        return "Se agotó el tiempo de espera de TTLock."
    if isinstance(result, ConnectionError):
        return "No se pudo establecer la conexión con TTLock."
    if isinstance(result, HTTPError) and result.response is not None:
        return f"TTLock respondió con un error HTTP {result.response.status_code}."
    return "La cerradura no confirmó la operación."


def _run_lock_task(task, report):
    report.append(f"- TAREA [{task.pk}] {task.task}")
    lock_ids = dict.fromkeys(lock_id for lock_id in task.lock_list.split(";") if lock_id)
    if not lock_ids:
        report.append("--- ERROR Falta seleccionar las cerraduras.")
        return False

    try:
        code, name, start, end = task.params.split(";")[:4]
        ini_date = datetime.strptime(start.split(".", 1)[0], "%Y-%m-%d %H:%M:%S")
        end_date = datetime.strptime(end.split(".", 1)[0], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        report.append("--- ERROR Los parámetros de la tarea no son válidos.")
        return False

    succeeded = True
    for lock_id in lock_ids:
        lock = None
        if lock_id.isdecimal():
            lock = Lock.objects.filter(project_uuid=task.project_uuid, pk=lock_id).first()
        if lock is None:
            report.append(f"--- ERROR Cerradura {lock_id} no disponible en el proyecto.")
            succeeded = False
            continue

        add_access = lock.add_card if task.task == "ADD CARD" else lock.set_code
        try:
            result = add_access(code, ini_date, end_date, name)
        except Exception as exc:
            result = exc
        if not result or isinstance(result, Exception):
            report.append(f"--- ERROR Cerradura [{lock.uuid} - ({lock.alias})]. {_lock_provider_failure(result)}")
            succeeded = False
        else:
            report.append(f"--- Cerradura [{lock.uuid} - ({lock.alias})] actualizada.")
    return succeeded


def locks_tasks_schedule(project_uuid, *, task_report=None):
    project = Project.objects.get(uuid=project_uuid)
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    report = []
    summary = {"processed": 0, "failed": 0}

    database = router.db_for_write(LockCron)
    supported_tasks = ("ADD CARD", "ADD CODE")
    pending = LockCron.objects.using(database).filter(
        project_uuid=project.uuid, done=False, task__in=supported_tasks,
    )
    task_ids = list(pending.order_by("pk").values_list("pk", flat=True))
    for task_id in task_ids:
        # The local cron and the API recheck done after acquiring the row lock.
        with transaction.atomic(using=database):
            task = pending.select_for_update().filter(pk=task_id).first()
            if task is None or task.task not in supported_tasks:
                continue
            task_lines = []
            succeeded = _run_lock_task(task, task_lines)
            report.extend(task_lines)
            if task_report is not None and not succeeded:
                task_report.append(task_lines[0])
                task_report.extend(line for line in task_lines[1:] if line.startswith("--- ERROR "))
            # Keep attempted tasks closed so partial failures do not replay writes.
            task.done = True
            task.save(update_fields=["done"])
        summary["processed"] += 1
        summary["failed"] += int(not succeeded)

    heading = f"Ejecución de tareas {project.name} {started_at}\n-----------------------------------------------------"
    execution_report = "\n".join([heading, *report])
    if summary["processed"]:
        plu = ProjectLockUser.objects.filter(project_uuid=project.uuid).first()
        if plu and plu.report_email:
            subject = f"Informe de tarea {project.name} {started_at}"
            send_email(subject, execution_report, settings.EMAIL_FROM_DEFAULT, [plu.report_email])
            execution_report += f"\n- Informe enviado a {plu.report_email}"
    print(execution_report)
    if task_report is not None and not summary["failed"]:
        task_report.extend(report)
    return summary


def wristband_access_schedule(project_uuid):
    zone = get_or_none(WristbandAccessZone, project_uuid)
    project_name = zone.project.name if zone != None and zone.project != None else "---"
    result = "Reseteo de pulseras {} {}\n".format(project_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    result += "-----------------------------------------------------\n"
    try:
        access_list = WristbandAccess.objects.filter(access_point__zone = zone)
        for item in access_list:
            if item.inside:
                wa = WristbandAccess.objects.filter(access_point__zone=zone,inside=False,date__gte=item.date,wristband=item.wristband).first()
                if wa == None:
                    result += "- Band [{}] {}: \n".format(item.date, item.wristband)
                    WristbandAccess.objects.create(wristband=item.wristband, access_point=item.access_point)
    except Exception as e:
        print("\n<br/>Error: {}".format(e))
    print(result)


