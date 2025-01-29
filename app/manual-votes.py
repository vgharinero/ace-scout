import sys

import firebase_admin
from constants import FIREBASE_CREDENTIALS
from firebase_admin import credentials, firestore

cred = credentials.Certificate(FIREBASE_CREDENTIALS)
firebase_admin.initialize_app(cred)
db = firestore.client()

if __name__ == '__main__':
    tid = sys.argv[1]
    season = sys.argv[2]
    uid = sys.argv[3]

    winner = input("Enter Winner: ").strip()
    finalist = input("Enter Finalist: ").strip()
    semifinalist_1 = input("Enter Semifinalist 1: ").strip()
    semifinalist_2 = input("Enter Semifinalist 2: ").strip()

    doc_ref = db.collection(f"users/{uid}/votes/{season}/tour").document(tid)
    data = {
        "id": tid,
        "winner": {"draw_name": winner},
        "finalist": {"draw_name": finalist},
        "semifinalists": {
            "draw_name_1": semifinalist_1,
            "draw_name_2": semifinalist_2
        }
    }

    doc_ref.set(data)
    print("Vote successfully saved to Firestore!")
