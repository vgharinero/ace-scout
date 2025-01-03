import http.client
import json
import pytz
import re
import pickle
import os
from crontab import CronTab
from datetime import datetime, timedelta
from geopy.geocoders import Nominatim
from timezonefinder import TimezoneFinder
from cachetools import cached, TTLCache
import firebase_admin
from firebase_admin import credentials, firestore

FIREBASE_CREDENTIALS = "service-account-key.json"
CACHE_FILE = "timezone_cache.pkl"
BASE_URL = "www.atptour.com"

def is_cache_file_outdated(file_path: str, months: int) -> bool:
    if not os.path.exists(file_path):
        return True
    file_mod_time = datetime.fromtimestamp(os.path.getmtime(file_path))
    cutoff_date = datetime.now() - timedelta(days=months * 30)
    return file_mod_time < cutoff_date

def load_cache():
    if is_cache_file_outdated(CACHE_FILE, 5):
        print(f">> Cache file {CACHE_FILE} is outdated. Removing it.")
        if os.path.exists(CACHE_FILE):
            os.remove(CACHE_FILE)
        return TTLCache(maxsize=1000, ttl=3600)
    else:
        print(f">> Loading cache from {CACHE_FILE}.")
        with open(CACHE_FILE, "rb") as f:
            return pickle.load(f)

def save_cache():
    with open(CACHE_FILE, "wb") as f:
        pickle.dump(cache, f)

cache = load_cache()
cred = credentials.Certificate(FIREBASE_CREDENTIALS)
firebase_admin.initialize_app(cred)
db = firestore.client()

geolocator = Nominatim(user_agent="ace_masters_crawler")
timezone_finder = TimezoneFinder()

@cached(cache)
def get_location(address: str):
    return geolocator.geocode(address, timeout=None)

def get_timezone(address: str, month: int, year: int) -> pytz.timezone:
    # print(f"\t>> Getting timezone for {address}")
    location = get_location(address)
    if not location:
        return pytz.utc

    latitude = location.latitude
    longitude = location.longitude

    timezone_str = timezone_finder.timezone_at(lng=longitude, lat=latitude)
    timezone = pytz.timezone(timezone_str)

    dt = datetime(year, month, 1)
    local_time = timezone.localize(dt, is_dst=None) 

    # print(f"\t>> Got {timezone}")
    return timezone

def schedule_one_time_job(script_path: str, run_date: datetime, log_file="/var/log/cron.log"):
    at_time = run_date.strftime('%H:%M %Y-%m-%d')
    command = f'echo "/usr/local/bin/python {script_path} >> /var/log/at.log 2>&1" | at {at_time}'

    subprocess.run(command, shell=True, check=True)
    print(f">> Scheduled job to run at {run_date} with command={command}")

class InvalidDateException(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(self.message)

def convert_to_utc(date_str: str, location: str) -> int:   
    # 5 - 16 March, 2025 | 24 February - 2 March, 2025 | 27 December, 2024 - 5 January, 2025
    date_match = re.match(r"((\d+)\s*(\w+)?,?\s*(\d+)?\s*-\s*)?(\d+)\s*(\w+),\s*(\d+)", date_str)
    if not date_match:
        raise InvalidDateException(date_str)

    big, start_day, start_month, start_year, end_day, end_month, end_year = date_match.groups()
    effective_start_day = start_day or end_day
    effective_start_month = start_month or end_month
    effective_start_year = start_year or end_year

    start_date = f"{effective_start_day}/{effective_start_month}/{effective_start_year} 00:00:00"
    end_date = f"{end_day}/{end_month}/{end_year} 23:59:00"

    start_timestamp = convert_to_utc_timestamp(start_date, location)
    end_timestamp = convert_to_utc_timestamp(end_date, location)

    return start_timestamp, end_timestamp

def convert_to_utc_timestamp(date_str: str, location: str) -> int:
    date_obj = datetime.strptime(date_str, "%d/%B/%Y %H:%M:%S")
    local_timezone = get_timezone(location, date_obj.month, date_obj.year) 
    local_time = local_timezone.localize(date_obj)
    utc_time = local_time.astimezone(pytz.utc)
    return int(utc_time.timestamp())

def parse_location(location: str) -> (list, str):
    locations = location.split(", ")
    cities = [city.strip() for city in locations[0].split("-")]
    return cities, locations[1] if len(locations) > 1 else "Unknown"

def get_data() -> dict:
    conn = http.client.HTTPSConnection(BASE_URL)
    conn.request("GET", "/en/-/tournaments/calendar/tour")
    res = conn.getresponse()
    return json.loads(res.read().decode("utf-8"))

def transform_data(data: dict) -> dict:
    result = {}
    for date_info in data["TournamentDates"]:
        year = int(date_info["DisplayDate"].split(", ")[1])

        if year not in result:
            result[year] = []

        for tournament in date_info["Tournaments"]:
            print(f">> Transforming - {tournament["Name"]}")

            cities, country = parse_location(tournament["Location"])
            start_timestamp, end_timestamp = convert_to_utc(tournament["FormattedDate"], tournament["Location"])

            results_date = datetime.fromtimestamp(end_timestamp) + timedelta(hours=12)
            schedule_one_time_job(f"results.py {tournament["Id"]}", results_date)

            tournament_data = {
                "id": tournament["Id"],
                "cities": cities,
                "country": country,
                "name": tournament["Name"],
                "outdoor": tournament["IndoorOutdoor"].lower() == "outdoor",
                "surface": tournament["Surface"],
                "type": tournament["Type"],
                "flag": f"https://{BASE_URL}{tournament["CountryFlagUrl"]}",
                "start": start_timestamp,
                "end": end_timestamp
            }

            # TODO: update year if end year is not equal to display date year

            result[year].append(tournament_data)
    
    return result

def set_to_firestore(data: dict):
    for year, tournaments in data.items():
        year_ref = db.collection("tournaments").document(str(year))
        year_ref.set({}, merge=True)

        for tournament in tournaments:
            print(f">> Setting in Firestore - {tournament["name"]}")
            tournament_id = tournament["id"]
            tour_ref = year_ref.collection("tour").document(tournament_id)
            tour_ref.set(tournament)

if __name__ == '__main__':
    data = get_data()
    transformed_data = transform_data(data)
    set_to_firestore(transformed_data)
    save_cache()