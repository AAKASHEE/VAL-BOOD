import urllib.request
import json
import time

def main():
    patient_id = "ce81027e-51c8-4e4f-9458-3c31dbe612f6"
    url = f"http://localhost:8001/match/search/{patient_id}"
    payload = {"top_n": 10000, "urgency": "normal"}
    
    print(f"Sending POST request to {url}...")
    start = time.time()
    
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req) as res:
            elapsed = time.time() - start
            data = json.loads(res.read().decode("utf-8"))
            print(f"Status: 200")
            print(f"Time taken: {elapsed:.4f} seconds")
            print(f"Returned donors count: {len(data.get('donors', []))}")
            print(f"Total matched donors in DB: {data.get('total_matched')}")
            
            # Print sample of the first donor
            if data.get("donors"):
                print("First matched donor:")
                print(data["donors"][0])
    except Exception as e:
        print(f"Error occurred: {e}")

if __name__ == "__main__":
    main()
