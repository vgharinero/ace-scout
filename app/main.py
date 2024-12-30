import http.client
import firebase_admin
from firebase_admin import credentials, firestore
import json

cred = credentials.Certificate("service-account-key.json")
firebase_admin.initialize_app(cred)
db = firestore.client()

def fetch_data():
	conn = http.client.HTTPSConnection("www.atptour.com")
	conn.request("GET", "/en/-/tournaments/calendar/tour")
	res = conn.getresponse()
	return json.loads(res.read().decode("utf-8"))
	
if __name__ == "__main__":
	data = fetch_data()
	#print(data)
	for month in data["TournamentDates"]:
		for tournament in month["Tournaments"]:
			print(tournament["Name"])
