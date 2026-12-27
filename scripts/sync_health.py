import datetime
import json
import os
from zoneinfo import ZoneInfo
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SHEET_ID = os.environ["SHEET_ID"]
TOKEN_INFO = json.loads(os.environ["GOOGLE_TOKEN_JSON"])
LOCAL_TZ = ZoneInfo("America/Denver")

creds = Credentials.from_authorized_user_info(TOKEN_INFO)
sheets = build("sheets", "v4", credentials=creds)
fitness = build("fitness", "v1", credentials=creds)

# Target yesterday in Mountain Time (00:00:00 to 23:59:59)
now_local = datetime.datetime.now(LOCAL_TZ)
target_date_obj = (now_local - datetime.timedelta(days=1)).date()
target_date = target_date_obj.isoformat()

start_dt = datetime.datetime.combine(
    target_date_obj, datetime.time.min, tzinfo=LOCAL_TZ
)
end_dt = datetime.datetime.combine(
    target_date_obj, datetime.time.max, tzinfo=LOCAL_TZ
)

start_ms = int(start_dt.timestamp() * 1000)
end_ms = int(end_dt.timestamp() * 1000)


def get_daily_aggregate(data_type_name):
  body = {
      "aggregateBy": [{"dataTypeName": data_type_name}],
      "bucketByTime": {"durationMillis": end_ms - start_ms},
      "startTimeMillis": start_ms,
      "endTimeMillis": end_ms,
  }
  try:
    res = (
        fitness.users()
        .dataset()
        .aggregate(userId="me", body=body)
        .execute()
    )
    return res.get("bucket", [])
  except Exception as e:
    print(f"Could not fetch {data_type_name}: {e}")
    return []


# 1. Steps
steps = ""
for b in get_daily_aggregate("com.google.step_count.delta"):
  for ds in b.get("dataset", []):
    for pt in ds.get("point", []):
      steps = pt["value"][0].get("intVal", steps)

# 2. Active minutes (Active Zone Minutes equivalent in Fit)
active_zone_mins = ""
for b in get_daily_aggregate("com.google.active_minutes"):
  for ds in b.get("dataset", []):
    for pt in ds.get("point", []):
      active_zone_mins = pt["value"][0].get("intVal", active_zone_mins)

# 3. Resting Heart Rate (bpm)
resting_hr = ""
for b in get_daily_aggregate("com.google.heart_rate.bpm"):
  for ds in b.get("dataset", []):
    for pt in ds.get("point", []):
      # value[0] = avg, value[1] = max, value[2] = min
      if len(pt["value"]) >= 3 and "fpVal" in pt["value"][2]:
        resting_hr = round(pt["value"][2]["fpVal"])

# 4. Sleep duration & wake time (uses Fit sleep sessions ending on target_date)
wake_time_mins = ""
sleep_hours = ""
sleep_score = ""
hrv_ms = ""

try:
  sessions_res = (
      fitness.users()
      .sessions()
      .list(
          userId="me",
          startTime=start_dt.isoformat(),
          endTime=end_dt.isoformat(),
          activityType=72,  # 72 = Sleep
      )
      .execute()
  )
  sessions = sessions_res.get("session", [])
  if sessions:
    total_ms = sum(
        int(s["endTimeMillis"]) - int(s["startTimeMillis"]) for s in sessions
    )
    sleep_hours = round(total_ms / (1000 * 60 * 60), 2)

    latest_end_ms = max(int(s["endTimeMillis"]) for s in sessions)
    wake_dt = datetime.datetime.fromtimestamp(
        latest_end_ms / 1000, tz=LOCAL_TZ
    )
    wake_time_mins = wake_dt.hour * 60 + wake_dt.minute
except Exception as e:
  print(f"Could not fetch sleep sessions: {e}")

print(
    f"Fetched for {target_date}: wake_mins={wake_time_mins}, "
    f"sleep_hrs={sleep_hours}, rhr={resting_hr}, steps={steps}, "
    f"active_mins={active_zone_mins}"
)

# 5. Find the matching date row in Daily_Log!A:A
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

# 6. Write Columns E through K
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
