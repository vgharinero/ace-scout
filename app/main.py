import json
import os
import pickle
import re
import subprocess
from datetime import datetime, timedelta
from typing import Any, Dict, List, Tuple

import firebase_admin
import pytz
from cachetools import TTLCache, cached
from constants import BASE_URL, CACHE_FILE, FIREBASE_CREDENTIALS, PLAYABLE_TOURNAMENTS
from firebase_admin import credentials, firestore
from geopy.geocoders import Nominatim
from timezonefinder import TimezoneFinder
from utils import get_page


def get_calendar_page() -> Dict[str, Any]:
    response = get_page('/en/-/tournaments/calendar/tour')
    return json.loads(response)


def is_cache_file_outdated(file_path: str, months: int) -> bool:
    if not os.path.exists(file_path):
        return True
    file_mod_time = datetime.fromtimestamp(os.path.getmtime(file_path))
    cutoff_date = datetime.now() - timedelta(days=months * 30)
    return file_mod_time < cutoff_date


def load_cache():
    if is_cache_file_outdated(CACHE_FILE, 5):
        print(f'>> Cache file {CACHE_FILE} is outdated. Removing it.')
        if os.path.exists(CACHE_FILE):
            os.remove(CACHE_FILE)
        return TTLCache(maxsize=1000, ttl=3600)
    else:
        print(f'>> Loading cache from {CACHE_FILE}.')
        with open(CACHE_FILE, 'rb') as f:
            return pickle.load(f)


def save_cache():
    with open(CACHE_FILE, 'wb') as f:
        pickle.dump(cache, f)


cache = load_cache()

cred = credentials.Certificate(FIREBASE_CREDENTIALS)
firebase_admin.initialize_app(cred)
db = firestore.client()

geolocator = Nominatim(user_agent='ace_masters_crawler')
timezone_finder = TimezoneFinder()


@cached(cache)
def get_location(address: str):
    return geolocator.geocode(address, timeout=None)  # type: ignore


def get_timezone(address: str, month: int, year: int):
    # print(f'\t>> Getting timezone for {address}')
    location: Any = get_location(address)
    if not location:
        return pytz.utc

    latitude = location.latitude
    longitude = location.longitude

    timezone_str = timezone_finder.timezone_at(
        lng=longitude, lat=latitude) or 'Europe/Madrid'
    timezone = pytz.timezone(timezone_str)

    dt = datetime(year, month, 1)
    timezone.localize(dt, is_dst=None)

    # print(f'\t>> Got {timezone}')
    return timezone


def schedule_one_time_job(script_path: str, run_date: datetime):
    at_time = run_date.strftime('%H:%M %Y-%m-%d')
    command = f'echo "/usr/local/bin/python {
        script_path} >> /var/log/at.log 2>&1" | at {at_time}'

    subprocess.run(command, shell=True, check=True)
    print(f'>> Scheduled job to run at {run_date} with command={command}')


class InvalidDateException(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(self.message)


def convert_to_utc(date_str: str, location: str) -> Tuple[int, int, int]:
    # 5 - 16 March, 2025 | 24 February - 2 March, 2025 | 27 December, 2024 - 5 January, 2025
    date_match = re.match(
        r'((\d+)\s*(\w+)?,?\s*(\d+)?\s*-\s*)?(\d+)\s*(\w+),\s*(\d+)', date_str
    )
    if not date_match:
        raise InvalidDateException(date_str)

    big, start_day, start_month, start_year, end_day, end_month, end_year = (
        date_match.groups()
    )
    effective_start_day = start_day or end_day
    effective_start_month = start_month or end_month
    effective_start_year = start_year or end_year

    start_date = f'{
        effective_start_day}/{effective_start_month}/{effective_start_year} 00:00:00'
    end_date = f'{end_day}/{end_month}/{end_year} 23:59:00'

    start_timestamp, _ = convert_to_utc_timestamp(start_date, location)
    end_timestamp, end_year = convert_to_utc_timestamp(end_date, location)

    return start_timestamp, end_timestamp, end_year


def convert_to_utc_timestamp(date_str: str, location: str) -> Tuple[int, int]:
    date_obj = datetime.strptime(date_str, '%d/%B/%Y %H:%M:%S')
    local_timezone = get_timezone(location, date_obj.month, date_obj.year)
    local_time = local_timezone.localize(date_obj)
    utc_time = local_time.astimezone(pytz.utc)
    return int(utc_time.timestamp()), utc_time.year


def parse_location(location: str) -> Tuple[List[str], str]:
    locations = location.split(', ')
    cities = [city.strip() for city in locations[0].split('-')]
    return cities, locations[1] if len(locations) > 1 else 'Unknown'


def extract_code_name(path: str) -> str:
    match = re.search(r'/tournaments/([^/]+)/', path)
    if match:
        return match.group(1)
    return ''


def extract_country(flag_str: str) -> str:
    match = re.compile(r"/-/media/images/flags/(.*?).svg").match(flag_str)
    return match.group(1) if match else flag_str


def transform_data(data: dict) -> dict:
    result = {}
    for date_info in data['TournamentDates']:
        year = int(date_info['DisplayDate'].split(', ')[1])

        if year not in result:
            result[year] = []

        for tournament in date_info['Tournaments']:
            print(f'>> Transforming - {tournament['Name']}')
            if tournament['Type'] not in PLAYABLE_TOURNAMENTS:
                print('\t>> Skipping as is not playable')
                continue

            code_name = extract_code_name(tournament['TournamentOverviewUrl'])
            cities, country = parse_location(tournament['Location'])
            start_timestamp, end_timestamp, end_year = convert_to_utc(
                tournament['FormattedDate'], tournament['Location']
            )

            # results_date = datetime.fromtimestamp(
            #     end_timestamp) + timedelta(hours=12)
            # schedule_one_time_job(
            #     f'results.py {tournament['Id']}', results_date)

            tournament_data = {
                'id': tournament['Id'],
                'code_name': code_name,
                'cities': cities,
                'country': country,
                'name': tournament['Name'],
                'outdoor': tournament['IndoorOutdoor'].lower() == 'outdoor',
                'surface': tournament['Surface'],
                'type': tournament['Type'],
                'flag': f'https://{BASE_URL}{tournament['CountryFlagUrl']}',
                'start': start_timestamp,
                'end': end_timestamp,
                'season': end_year
            }

            if end_year != year:
                if end_year not in result:
                    result[end_year] = []
                year = end_year
            result[year].append(tournament_data)

    for year in list(result):
        if len(result[year]) == 0:
            del result[year]

    return result


def set_to_firestore(data: dict):
    for year, tournaments in data.items():
        year_ref = db.collection('tournaments').document(str(year))
        year_ref.set({}, merge=True)

        for tournament in tournaments:
            print(f'>> Setting in Firestore - {tournament['name']}')
            tournament_id = tournament['id']
            tour_ref = year_ref.collection('tour').document(tournament_id)
            tour_ref.set(tournament)


if __name__ == '__main__':
    data = get_calendar_page()
    transformed_data = transform_data(data)
    set_to_firestore(transformed_data)
    save_cache()
