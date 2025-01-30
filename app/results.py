

import sys
from typing import Any, Dict, Optional, Tuple

import firebase_admin
from bs4 import BeautifulSoup, ResultSet, Tag
from constants import BATCH_SIZE_LIMIT, FIREBASE_CREDENTIALS, TOURNAMENT_MULTIPLIERS
from firebase_admin import credentials, firestore
from google.cloud.firestore import Increment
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
    print('Redirect not detected: archive NOT available')
    return False


def first_name_as_initial(draw_name: str) -> str:
    first, last = draw_name.split(' ', 1)
    return f'{first[0]}. {last}'


def extract_first_and_second(items: ResultSet[Tag]) -> Tuple[str, str]:
    # Check if looking for text "Final" makes more sense
    final_item = items[0]
    final_players = process_item(final_item)
    if not final_players or len(final_players) != 2:
        raise Exception("Could not found 1st and 2nd")

    return first_name_as_initial(final_players[0]["draw_name"]), first_name_as_initial(final_players[1]["draw_name"])


def extract_semifinalists(items: ResultSet[Tag]) -> Tuple[str, str]:
    # Check if looking for text "Semifinals" makes more sense
    semifinals_item = items[1]
    semifinals_players = process_item(semifinals_item)
    if not semifinals_players or len(semifinals_players) != 4:
        raise Exception("Could not found 3rd and 4th")

    return first_name_as_initial(semifinals_players[1]["draw_name"]), first_name_as_initial(semifinals_players[3]["draw_name"])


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
        if has_been_redirected(soup):
            results_page = get_archived_results_page(tid, name, season)
            soup = BeautifulSoup(results_page, 'html.parser')
        else:
            matchs = soup.find_all('strong', string=lambda t: 'Final' in t)
            if len(matchs) == 0:
                print('Final is not present yet')
                return None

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


def calculate_points(votes: Dict[str, Any], results: Dict[str, Any], tournament_type: str):
    semifinalists_matches = set([votes['semifinalists']['draw_name_1'],
                                votes['semifinalists']['draw_name_2']]) & set(results['semifinalists'])

    return [p * TOURNAMENT_MULTIPLIERS[tournament_type] for p in [
        3 if votes['winner']['draw_name'] == results['winner'] else 0,
        2 if votes['finalist']['draw_name'] == results['finalist'] else 0,
        len(semifinalists_matches)
    ]]


def update_groups(tid: str, season: str, results: Dict[str, Any], tournament_type: str):
    batch = db.batch()
    operation_count = 0

    def check_and_reset_batch():
        nonlocal operation_count, batch
        if operation_count >= BATCH_SIZE_LIMIT:
            batch.commit()
            print('[INFO] Commit and reset')
            batch = db.batch()
            operation_count = 0

    users = db.collection('users').stream()
    for user in users:
        check_and_reset_batch()

        user_votes_season_ref = db.collection('users').document(
            user.id).collection('votes').document(season)
        user_vote_ref = user_votes_season_ref.collection('tour').document(tid)
        user_vote = user_vote_ref.get()

        if user_vote.exists and 'draw_name' in user_vote.to_dict()['winner']:
            user_points = calculate_points(
                user_vote.to_dict(), results, tournament_type)
            total_user_points = sum(user_points)
            batch.update(user_vote_ref, {
                'points': total_user_points,
                'winner.actual': results['winner'],
                'winner.points': user_points[0],
                'finalist.actual': results['finalist'],
                'finalist.points': user_points[1],
                'semifinalists.actual_1': results['semifinalists'][0],
                'semifinalists.actual_2': results['semifinalists'][1],
                'semifinalists.points': user_points[2],
            })

            operation_count += 1
            print(f'>> Updating user {
                  user.id} with points={total_user_points}')

            user_dict = user.to_dict()
            if 'groups' in user_dict:
                for group in user_dict['groups']:
                    check_and_reset_batch()

                    group_ref = db.collection('groups').document(group)
                    member = f'members.{user.id}'
                    batch.update(
                        group_ref, {member: Increment(total_user_points)})
                    # batch.update(
                    #     group_ref, {member: total_user_points})

                    operation_count += 1
                    print(f'\t>> Updating group {group}')

        else:
            user_votes_season = user_votes_season_ref.get()
            if not user_votes_season.exists:
                batch.set(user_votes_season_ref, {})
            batch.set(user_vote_ref, {
                'id': tid,
                'winner': {'actual': results['winner']},
                'finalist': {'actual': results['finalist']},
                'semifinalists': {'actual_1': results['semifinalists'][0], 'actual_2': results['semifinalists'][1]},
            })

            operation_count += 1
            print(f'>> Setting user {user.id} with actual values')

    if operation_count > 0:
        batch.commit()
        print('[INFO] Final batch committed')


def set_to_firestore(tid: str, season: str, results: Dict[str, Any], tournament_type: str):
    tournament_ref = db.collection('tournaments').document(
        season).collection('tour').document(tid)
    tournament_ref.update({'results': results})
    update_groups(tid, season, results, tournament_type)


if __name__ == '__main__':
    tid = sys.argv[1]
    code_name = sys.argv[2]
    season = sys.argv[3]
    tournament_type = sys.argv[4]

    results = scrape_results(tid, code_name, season)
    if not results:
        exit(-1)

    set_to_firestore(tid, season, results, tournament_type)
