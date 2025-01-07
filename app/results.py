

import sys
from typing import Any, Dict, Optional, Tuple

import firebase_admin
from bs4 import BeautifulSoup, ResultSet, Tag
from constants import FIREBASE_CREDENTIALS
from firebase_admin import credentials, firestore
from utils import get_page, process_item

cred = credentials.Certificate(FIREBASE_CREDENTIALS)
firebase_admin.initialize_app(cred)
db = firestore.client()


def get_results_page(tid: str, name: str):
    return get_page(
        f'/en/scores/current/{name}/{tid}/results')


def get_archived_results_page(tid: str, name: str, season: str):
    return get_page(
        f'/en/scores/archive/{name}/{tid}/{season}/results')


def has_been_redirected(soup: BeautifulSoup) -> bool:
    title = soup.find('title')
    if title and title.text.strip() == 'Object moved':
        redirect_message = soup.find('h2')
        if redirect_message and 'Object moved to' in redirect_message.text:
            return True
    print('Redirect not detected: result are NOT available')
    return False


def extract_first_and_second(items: ResultSet[Tag]) -> Tuple[str, str]:
    # Check if looking for text "Final" makes more sense
    final_item = items[0]
    final_players = process_item(final_item)
    if not final_players or len(final_players) != 2:
        raise Exception("Could not found 1st and 2nd")

    return final_players[0]["code_name"], final_players[1]["code_name"]


def extract_semifinalists(items: ResultSet[Tag]) -> Tuple[str, str]:
    # Check if looking for text "Semifinals" makes more sense
    semifinals_item = items[1]
    semifinals_players = process_item(semifinals_item)
    if not semifinals_players or len(semifinals_players) != 4:
        raise Exception("Could not found 3rd and 4th")

    return semifinals_players[1]["code_name"], semifinals_players[3]["code_name"]


def extract_accordion_items(soup: BeautifulSoup) -> Optional[ResultSet[Tag]]:
    acccordion = soup.find("div", class_="atp_accordion-items")
    if not acccordion or type(acccordion) is not Tag:
        print('Error: "atp_accordion-items" not found')
        return None

    items = acccordion.find_all("div", class_="atp_accordion-item")
    if not items or type(items) is not ResultSet:
        print('Error: None "atp_accordion-item" found in "atp_accordion-items".')
        return None

    return items


def scrape_results(tid: str, name: str, season: str):
    results_page = get_results_page(tid, name)
    soup = BeautifulSoup(results_page, 'html.parser')

    try:
        if not has_been_redirected(soup):
            return None

        results_page = get_archived_results_page(tid, name, season)
        soup = BeautifulSoup(results_page, 'html.parser')

        items = extract_accordion_items(soup)
        if not items:
            return None

        first, second = extract_first_and_second(items)
        semifinalists = extract_semifinalists(items)

        return {
            "winner": first,
            "finalist": second,
            "semifinalists": semifinalists
        }

    except Exception as e:
        print(f'An error occurred while scraping data: {e}')


def set_to_firestore(tournament_id: str, season: str, results: Dict[str, Any]):
    tournament_ref = db.collection('tournaments').document(
        season).collection('tour').document(tournament_id)
    tournament_ref.update({'results': results})


if __name__ == '__main__':
    tid = sys.argv[1]
    code_name = sys.argv[2]
    season = sys.argv[3]

    results = scrape_results(tid, code_name, season)
    if not results:
        exit(-1)

    set_to_firestore(tid, season, results)
