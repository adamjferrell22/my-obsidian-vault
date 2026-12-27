import datetime
import json
import os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SHEET_ID = os.environ["SHEET_ID"]
TOKEN_INFO = json.loads(os.environ["GOOGLE_TOKEN_JSON"])

creds = Credentials.from_authorized_user_info(TOKEN_INFO)
sheets = build("sheets", "v4", credentials=creds)

# Target yesterday's date so sleep and full-day step counts are finished
target_date = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()

# Placeholder values until we wire up your live Google Health / Fitbit endpoints
health_values = {
    "wake_time_mins": "",
    "sleep_hours": "",
    "sleep_score": "",
    "resting_hr": "",
    "hrv_ms": "",
    "steps": "",
    "active_zone_mins": "",
}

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
          health_values["wake_time_mins"],
          health_values["sleep_hours"],
          health_values["sleep_score"],
          health_values["resting_hr"],
          health_values["hrv_ms"],
          health_values["steps"],
          health_values["active_zone_mins"],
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
