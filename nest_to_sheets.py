"""
Pull Nest thermostat data via Google Smart Device Management API
and append it as a new row in a Google Sheet.

Required environment variables (or edit the CONFIG section below):
  NEST_PROJECT_ID       - GCP project ID for Device Access
  NEST_DEVICE_ID        - Nest thermostat device ID
  GOOGLE_SHEET_ID       - Spreadsheet ID from the sheet URL
  GOOGLE_SHEET_RANGE    - Sheet name + append range, e.g. "Sheet1!A:Z"
  GOOGLE_CREDENTIALS    - Path to a service-account JSON key file

Both the Smart Device Management API and the Sheets API must be enabled
in the same GCP project, and the service account must have:
  - Device Access project access (added via the Device Access Console)
  - Editor access on the target spreadsheet
"""

import json
import os
import sys
from datetime import datetime, timezone

from google.oauth2 import service_account
from googleapiclient.discovery import build

# ---------------------------------------------------------------------------
# CONFIG — values are read from env vars; fall back to the literals below.
# ---------------------------------------------------------------------------
PROJECT_ID    = os.getenv("NEST_PROJECT_ID",    "YOUR_PROJECT_ID")
DEVICE_ID     = os.getenv("NEST_DEVICE_ID",     "YOUR_DEVICE_ID")
SHEET_ID      = os.getenv("GOOGLE_SHEET_ID",    "YOUR_SPREADSHEET_ID")
SHEET_RANGE   = os.getenv("GOOGLE_SHEET_RANGE", "Sheet1!A:Z")
CREDS_FILE    = os.getenv("GOOGLE_CREDENTIALS", "service_account.json")

SCOPES = [
    "https://www.googleapis.com/auth/sdm.service",
    "https://www.googleapis.com/auth/spreadsheets",
]

# SDM API base URL
SDM_BASE = "https://smartdevicemanagement.googleapis.com/v1"


def build_credentials():
    return service_account.Credentials.from_service_account_file(
        CREDS_FILE, scopes=SCOPES
    )


def get_thermostat_data(creds):
    """Fetch traits from the Nest thermostat via the SDM REST API."""
    import google.auth.transport.requests

    session = google.auth.transport.requests.AuthorizedSession(creds)
    device_path = f"enterprises/{PROJECT_ID}/devices/{DEVICE_ID}"
    url = f"{SDM_BASE}/{device_path}"

    response = session.get(url)
    response.raise_for_status()
    return response.json()


def parse_thermostat_traits(device_json):
    """
    Extract the most useful fields from the device traits payload.
    Returns a flat dict ready to be written as a spreadsheet row.
    """
    traits = device_json.get("traits", {})

    def trait(name, *keys, default=None):
        data = traits.get(f"sdm.devices.traits.{name}", {})
        for key in keys:
            if isinstance(data, dict):
                data = data.get(key, default)
            else:
                return default
        return data

    # Temperature (Celsius) — convert to Fahrenheit as well
    ambient_c = trait("Temperature", "ambientTemperatureCelsius")
    ambient_f = round(ambient_c * 9 / 5 + 32, 1) if ambient_c is not None else None

    # Heat/cool setpoint
    heat_c = trait("ThermostatTemperatureSetpoint", "heatCelsius")
    cool_c = trait("ThermostatTemperatureSetpoint", "coolCelsius")
    heat_f = round(heat_c * 9 / 5 + 32, 1) if heat_c is not None else None
    cool_f = round(cool_c * 9 / 5 + 32, 1) if cool_c is not None else None

    return {
        "timestamp":           datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "device_id":           DEVICE_ID,
        "ambient_temp_c":      ambient_c,
        "ambient_temp_f":      ambient_f,
        "humidity_pct":        trait("Humidity", "ambientHumidityPercent"),
        "hvac_status":         trait("ThermostatHvac", "status"),
        "mode":                trait("ThermostatMode", "mode"),
        "heat_setpoint_c":     heat_c,
        "heat_setpoint_f":     heat_f,
        "cool_setpoint_c":     cool_c,
        "cool_setpoint_f":     cool_f,
        "connectivity":        trait("Connectivity", "status"),
    }


HEADER = [
    "timestamp", "device_id",
    "ambient_temp_c", "ambient_temp_f",
    "humidity_pct", "hvac_status", "mode",
    "heat_setpoint_c", "heat_setpoint_f",
    "cool_setpoint_c", "cool_setpoint_f",
    "connectivity",
]


def ensure_header(sheets_service):
    """Write the header row if the sheet is empty."""
    result = (
        sheets_service.spreadsheets()
        .values()
        .get(spreadsheetId=SHEET_ID, range=SHEET_RANGE)
        .execute()
    )
    if not result.get("values"):
        sheets_service.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=SHEET_RANGE,
            valueInputOption="RAW",
            insertDataOption="INSERT_ROWS",
            body={"values": [HEADER]},
        ).execute()
        print("Header row written.")


def append_row(sheets_service, data: dict):
    row = [data.get(col, "") for col in HEADER]
    sheets_service.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range=SHEET_RANGE,
        valueInputOption="RAW",
        insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()
    return row


def main():
    for var, val, placeholder in [
        ("NEST_PROJECT_ID",    PROJECT_ID,  "YOUR_PROJECT_ID"),
        ("NEST_DEVICE_ID",     DEVICE_ID,   "YOUR_DEVICE_ID"),
        ("GOOGLE_SHEET_ID",    SHEET_ID,    "YOUR_SPREADSHEET_ID"),
        ("GOOGLE_CREDENTIALS", CREDS_FILE,  "service_account.json"),
    ]:
        if val == placeholder:
            sys.exit(f"ERROR: set {var} before running (env var or edit CONFIG).")

    print("Authenticating …")
    creds = build_credentials()

    print("Fetching thermostat data …")
    device_json = get_thermostat_data(creds)

    data = parse_thermostat_traits(device_json)
    print("Parsed data:")
    for k, v in data.items():
        print(f"  {k}: {v}")

    print("Connecting to Google Sheets …")
    sheets_service = build("sheets", "v4", credentials=creds)

    ensure_header(sheets_service)

    row = append_row(sheets_service, data)
    print(f"Row appended: {row}")


if __name__ == "__main__":
    main()
