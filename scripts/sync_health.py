import datetime
import json
import os
from zoneinfo import ZoneInfo

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SHEET_ID = os.environ["SHEET_ID"]
HEALTH_TOKEN_INFO = json.loads(os.environ["GOOGLE_TOKEN_JSON"])
SHEETS_TOKEN_INFO = json.loads(os.environ["GOOGLE_SHEETS_TOKEN_JSON"])
LOCAL_TZ = ZoneInfo("America/Denver")

health_creds = Credentials.from_authorized_user_info(HEALTH_TOKEN_INFO)
if not health_creds.valid and health_creds.refresh_token:
    health_creds.refresh(Request())

sheets_creds = Credentials.from_authorized_user_info(SHEETS_TOKEN_INFO)
if not sheets_creds.valid and sheets_creds.refresh_token:
    sheets_creds.refresh(Request())

headers = {"Authorization": f"Bearer {health_creds.token}"}
BASE_URL = "https://health.googleapis.com/v4/users/me/dataTypes"

sheets = build("sheets", "v4", credentials=sheets_creds)

# Target yesterday in Mountain Time
now_local = datetime.datetime.now(LOCAL_TZ)
target_date_obj = (now_local - datetime.timedelta(days=1)).date()
target_date = target_date_obj.isoformat()
next_date = (target_date_obj + datetime.timedelta(days=1)).isoformat()

start_dt = datetime.datetime.combine(
    target_date_obj, datetime.time.min, tzinfo=LOCAL_TZ
)
end_dt = datetime.datetime.combine(
    target_date_obj, datetime.time.max, tzinfo=LOCAL_TZ
)


def list_points(data_type, filter_expr):
    url = f"{BASE_URL}/{data_type}/dataPoints"
    try:
        r = requests.get(
            url, headers=headers, params={"filter": filter_expr}, timeout=30
        )
        r.raise_for_status()
        return r.json().get("dataPoints", [])
    except Exception as e:
        details = r.text if "r" in locals() else ""
        print(f"Could not fetch {data_type}: {e} | {details}")
        return []


def daily_sum(data_type, field_prefix, value_key):
    start_iso = start_dt.astimezone(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    end_iso = end_dt.astimezone(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    f = (
        f'{field_prefix}.interval.start_time >= "{start_iso}" '
        f'AND {field_prefix}.interval.start_time < "{end_iso}"'
    )
    points = list_points(data_type, f)
    total = 0
    found = False
    for pt in points:
        payload = pt.get(field_prefix, {})
        val = payload.get(value_key)
        if val is not None:
            total += int(val)
            found = True
    return total if found else ""


# 1. Steps & Active Zone Minutes
steps = daily_sum("steps", "steps", "count")
# Active Zone Minutes
start_iso = start_dt.astimezone(datetime.timezone.utc).strftime(
    "%Y-%m-%dT%H:%M:%SZ"
)
end_iso = end_dt.astimezone(datetime.timezone.utc).strftime(
    "%Y-%m-%dT%H:%M:%SZ"
)
azm_pts = list_points(
    "active-zone-minutes",
    f'active_zone_minutes.interval.start_time >= "{start_iso}" '
    f'AND active_zone_minutes.interval.start_time < "{end_iso}"',
)
print("DEBUG AZM:", azm_pts[:2])

active_zone_mins = ""
if azm_pts:
    total_azm = 0
    for pt in azm_pts:
        azm_data = pt.get("activeZoneMinutes", {})
        val = (
            azm_data.get("activeZoneMinutes")
            or azm_data.get("count")
            or azm_data.get("minutes")
            or 0
        )
        total_azm += int(val)
    if total_azm > 0:
        active_zone_mins = total_azm
        
# 2. Daily Resting Heart Rate
resting_hr = ""
rhr_pts = list_points(
    "daily-resting-heart-rate",
    f'daily_resting_heart_rate.date >= "{target_date}" '
    f'AND daily_resting_heart_rate.date < "{next_date}"',
)
print("DEBUG RHR:", rhr_pts)
if rhr_pts:
    rhr_data = rhr_pts[0].get("dailyRestingHeartRate", {})
    resting_hr = rhr_data.get("beatsPerMinute", "")

# 3. Daily HRV (ms)
hrv_ms = ""
hrv_pts = list_points(
    "daily-heart-rate-variability",
    f'daily_heart_rate_variability.date >= "{target_date}" '
    f'AND daily_heart_rate_variability.date < "{next_date}"',
)
print("DEBUG HRV:", hrv_pts)
if hrv_pts:
    hrv_data = hrv_pts[0].get("dailyHeartRateVariability", {})
    hrv_ms = hrv_data.get("averageHeartRateVariabilityMilliseconds", "")

# 4. Sleep duration & wake time (sleep sessions ending on yesterday)
wake_time_mins = ""
sleep_hours = ""
sleep_score = ""
start_iso = start_dt.astimezone(datetime.timezone.utc).strftime(
    "%Y-%m-%dT%H:%M:%SZ"
)
end_iso = end_dt.astimezone(datetime.timezone.utc).strftime(
    "%Y-%m-%dT%H:%M:%SZ"
)
sleep_pts = list_points(
    "sleep",
    f'sleep.interval.end_time >= "{start_iso}" '
    f'AND sleep.interval.end_time < "{end_iso}"',
)
if sleep_pts:
    total_mins = 0
    latest_end = None
    for s in sleep_pts:
        sl = s.get("sleep", {})
        summary = sl.get("summary", {})
        total_mins += int(summary.get("minutesAsleep", 0))
        end_str = sl.get("interval", {}).get("endTime")
        if end_str:
            dt_end = datetime.datetime.fromisoformat(
                end_str.replace("Z", "+00:00")
            )
            if latest_end is None or dt_end > latest_end:
                latest_end = dt_end
    if total_mins > 0:
        sleep_hours = round(total_mins / 60, 2)
    if latest_end:
        wake_local = latest_end.astimezone(LOCAL_TZ)
        wake_time_mins = wake_local.hour * 60 + wake_local.minute

print(
    f"Fetched for {target_date}: wake_mins={wake_time_mins}, "
    f"sleep_hrs={sleep_hours}, rhr={resting_hr}, hrv={hrv_ms}, "
    f"steps={steps}, active_mins={active_zone_mins}"
)

# 5. Match date row in Daily_Log!A:A and write E:K
res = (
    sheets.spreadsheets()
    .values()
    .get(spreadsheetId=SHEET_ID, range="Daily_Log!A:A")
    .execute()
)
rows = res.get("values", [])

row_num = None
for i, row in enumerate(rows, start=1):
    if row and row[0] == target_date:
        row_num = i
        break

if row_num:
    update_range = f"Daily_Log!E{row_num}:K{row_num}"
    body = {
        "values": [[
            wake_time_mins,
            sleep_hours,
            sleep_score,
            resting_hr,
            hrv_ms,
            steps,
            active_zone_mins,
        ]]
    }
    sheets.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=update_range,
        valueInputOption="USER_ENTERED",
        body=body,
    ).execute()
    print(f"Updated health metrics for {target_date} at row {row_num}")
else:
    print(f"No row found for {target_date} yet.")
