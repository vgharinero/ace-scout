import sys
from typing import List, Optional

import firebase_admin
from bs4 import BeautifulSoup, Tag
from constants import FIREBASE_CREDENTIALS
from firebase_admin import credentials, firestore
from utils import Player, get_page, process_item

cred = credentials.Certificate(FIREBASE_CREDENTIALS)
firebase_admin.initialize_app(cred)
db = firestore.client()


def get_draws_page(tid: str, name: str):
    return get_page(f'/en/scores/archive/{name}/{tid}/2025/draws')


def has_been_redirected(soup: BeautifulSoup) -> bool:
    title = soup.find('title')
    if title and title.text.strip() == 'Object moved':
        redirect_message = soup.find('h2')
        if redirect_message and 'Object moved to' in redirect_message.text:
            print('Detected redirect: resource does not exist yet.')
            return True
    return False


def only_qualifying(soup: BeautifulSoup) -> bool:
    active_tab = soup.find('a', class_='tab-switcher-link--active')
    if active_tab and 'Qual' in active_tab.text.strip():
        print('Only qualifying is available currently')
        return True
    return False

    return '', ''


def extract_draw_content(soup: BeautifulSoup) -> Optional[Tag]:
    draw_round_1 = soup.find('div', class_='draw-round-1')
    if not draw_round_1 or type(draw_round_1) is not Tag:
        print('Error: "draw-round-1" not found.')
        return None

    draw_content = draw_round_1.find('div', class_='draw-content')
    if not draw_content or type(draw_content) is not Tag:
        print('Error: "draw-content" not found in "draw-round-1".')
        return None

    return draw_content


def scrape_draws(tid: str, name: str):
    players: List[Player] = []

    draws_page = get_draws_page(tid, name)
    soup = BeautifulSoup(draws_page, 'html.parser')

    try:
        if has_been_redirected(soup):
            return None
        if only_qualifying(soup):
            return None

        draw_content = extract_draw_content(soup)
        if not draw_content:
            return None

        for draw_item in draw_content.find_all('div', recursive=False):
            draw_players = process_item(draw_item)
            if draw_players:
                players.extend(draw_players)

    except Exception as e:
        print(f'An error occurred while scraping data: {e}')

    return players


def set_to_firestore(tid: str, season: str, players: List[Player]):
    tournament_ref = db.collection('tournaments').document(
        season).collection('tour').document(tid)
    tournament_ref.update({'players': players})


if __name__ == '__main__':
    tid = sys.argv[1]
    code_name = sys.argv[2]
    season = sys.argv[3]

    players = scrape_draws(tid, code_name)
    if not players:
        exit(-1)

    set_to_firestore(tid, season, players)
