"""Run the daily reports every evening at REPORT_TIME (default 21:00, Phnom Penh time).

If the service starts after today's run time and today's chain report is missing
(for example the machine was off at 21:00), it catches up straight away.
"""

import os
import time
from datetime import datetime, timedelta

from common.config import env, setup_logging
from reports.daily import LOCAL_TZ, REPORTS_DIR, generate

log = setup_logging("report-scheduler")


def run_time():
    hh, mm = env("REPORT_TIME", "21:00").split(":")
    return int(hh), int(mm)


def next_run(now):
    hh, mm = run_time()
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return target if target > now else target + timedelta(days=1)


def already_done(day):
    return os.path.exists(os.path.join(REPORTS_DIR, day.isoformat(), "CHAIN.html"))


def run_once(day):
    try:
        generate(day)
    except Exception:  # noqa: BLE001 - keep the scheduler alive; try again tomorrow
        log.exception("Daily report for %s failed", day)


def main():
    hh, mm = run_time()
    log.info("Daily reports scheduled for %02d:%02d Phnom Penh time; output in %s", hh, mm, REPORTS_DIR)
    now = datetime.now(LOCAL_TZ)
    if (now.hour, now.minute) >= (hh, mm) and not already_done(now.date()):
        log.info("Missed today's run; generating now")
        run_once(now.date())
    while True:
        now = datetime.now(LOCAL_TZ)
        target = next_run(now)
        log.info("Next report at %s", target.strftime("%Y-%m-%d %H:%M"))
        # Sleep in short steps so a changed system clock or a suspended laptop cannot skip a day.
        while datetime.now(LOCAL_TZ) < target:
            time.sleep(min(30, max(1, (target - datetime.now(LOCAL_TZ)).total_seconds())))
        run_once(target.date())


if __name__ == "__main__":
    main()
