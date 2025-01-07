import http.client
import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

from bs4 import BeautifulSoup, Tag
from constants import BASE_URL

type Player = Dict[str, str]


def get_page(url: str) -> str:
    conn = http.client.HTTPSConnection(BASE_URL)
    conn.request("GET", quote(url, safe='/'))
    res = conn.getresponse()
    return res.read().decode("utf-8")


def get_player_overview_page(player_id: str, player_name: str):
    return get_page(f'/en/players/{player_name}/{player_id}/overview')


def get_first_href(href: str | List[str]):
    return href if type(href) is str else href[0]


def extract_id_and_code_name(url_path: str) -> Tuple[str, str]:
    match = re.search(r'/players/([^/]+)/([^/]+)/', url_path)
    if match:
        return match.group(1), match.group(2)
    return '', ''


def convert_flag_url(href: str):
    sep = '#flag-'
    try:
        if sep in href:
            country_code = href.split(sep)[-1]
            return f'https://{BASE_URL}/-/media/images/flags/{country_code}.svg'
        else:
            raise ValueError(f'Invalid URL format: Missing {sep}')
    except Exception as e:
        print(f'Error converting URL: {e}')
        return ''


def scrape_player_overview(html: str) -> Tuple[str, str]:
    soup = BeautifulSoup(html, 'html.parser')
    player_name_div = soup.find('div', class_='player_name')
    if not player_name_div:
        print('Error: "player_name" div not found.')
        return '', ''
    name_span = player_name_div.find('span')
    if not name_span or type(name_span) is not Tag:
        print('Error: Name span not found in "player_name" div.')
        return '', ''

    full_name = name_span.text.strip()
    name_parts = full_name.split()

    if len(name_parts) >= 2:
        first_name = name_parts[0]
        last_name = ' '.join(name_parts[1:])
        return first_name, last_name
    else:
        print(f'Unexpected name format: "{full_name}"')
        return '', ''


def process_item(item: Tag) -> Optional[List[Player]]:
    stats_items = item.find_all('div', class_='stats-item')

    players: List[Player] = []
    for stat_item in stats_items:
        player = extract_player_data(stat_item)
        if player:
            players.append(player)

    return players


def extract_player_data(stat_item: Tag) -> Optional[Player]:
    flag_element = stat_item.find('use')
    flag_url: Optional[str]
    if flag_element and type(flag_element) is Tag and 'href' in flag_element.attrs:
        href = get_first_href(flag_element['href'])
        flag_url = convert_flag_url(href)

    name = stat_item.find('div', class_='name')
    if not name or type(name) is int:
        print('Error: "name" not found in "stats-item". Skipping.')
        return None

    name_link = name.find('a')
    if name_link and type(name_link) is Tag and 'href' in name_link.attrs:
        draw_name = name_link.text.strip()
        print(f'>> Transforming - {draw_name}')

        href = get_first_href(name_link['href'])
        code_name, player_id = extract_id_and_code_name(href)

        player_overview_page = get_player_overview_page(player_id, code_name)
        first_name, last_name = scrape_player_overview(player_overview_page)

        return {
            'id': player_id,
            'first_name': first_name,
            'last_name': last_name,
            'draw_name': draw_name,
            'code_name': code_name,
            'flag': flag_url,
        }

    else:
        other_name = name.text.strip()
        print(f'>> Transforming - {other_name}')

        if other_name == 'Bye':
            return None

        elif other_name == 'Qualifier':
            return {
                'id': 'other',
                'draw_name': 'Other',
            }

        else:
            print(f'Unknown player type: {other_name}. Skipping.')
            return None
