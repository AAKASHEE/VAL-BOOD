import requests
import time

def main():
    patient_id = "ce81027e-51c8-4e4f-9458-3c31dbe612f6"
    url = f"http://localhost:8001/match/search/{patient_id}"
    payload = {"top_n": 10000, "urgency": "normal"}
    
    print(f"Sending request to {url}...")
    start = time.time()
    r = requests.post(url, json=payload)
    end = time.time()
    
    elapsed = end - start
    print(f"Response status: {r.status_code}")
    print(f"Time taken: {elapsed:.4f} seconds")
    
    if r.status_code == 200:
        data = r.json()
        donors = data.get("donors", [])
        total_matched = data.get("total_matched", 0)
        print(f"Successfully matched: {len(donors)} top donors returned.")
        print(f"Total verified compatible matched in DB: {total_matched}")
        if donors:
            print("Top matched donor sample:")
            print(donors[0])
    else:
        print("Error details:")
        print(r.text)

if __name__ == "__main__":
    main()
