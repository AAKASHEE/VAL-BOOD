import os
import json
import asyncio
import random
from datetime import datetime
from sqlalchemy import insert

# Set local database URL if not set
os.environ["DATABASE_URL"] = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:valblood_dev@localhost:5432/valblood")

from shared.db import init_db, db_session
from shared.models import (
    Person, Donor, Patient, AntigenProfile, GuardianCircle, 
    TransfusionRequest, TransfusionEvent, DonorSignal, BloodInventory, Hospital
)

# Helper to parse datetime strings
def parse_dt(dt_str):
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except Exception:
        return None

async def seed_from_jsonl():
    print("Initializing database tables...")
    await init_db()

    data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "seed")
    if not os.path.exists(data_dir):
        print(f"Error: Seed directory not found at {data_dir}")
        return

    print("Clearing existing data...")
    async with db_session() as session:
        await session.execute(BloodInventory.__table__.delete())
        await session.execute(DonorSignal.__table__.delete())
        await session.execute(TransfusionEvent.__table__.delete())
        await session.execute(GuardianCircle.__table__.delete())
        await session.execute(TransfusionRequest.__table__.delete())
        await session.execute(AntigenProfile.__table__.delete())
        await session.execute(Donor.__table__.delete())
        await session.execute(Patient.__table__.delete())
        await session.execute(Person.__table__.delete())
        await session.commit()
    print("Database cleared.")

    # 1. Load Persons
    print("Seeding Persons...")
    persons = []
    with open(os.path.join(data_dir, "persons.jsonl"), "r", encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            persons.append({
                "id": item["id"],
                "role": item["role"],
                "name": item["name"],
                "phone": item["phone"],
                "language": item["language"],
                "city": item["city"],
                "created_at": parse_dt(item.get("created_at"))
            })
    
    async with db_session() as session:
        # Insert in chunks
        chunk_size = 5000
        for i in range(0, len(persons), chunk_size):
            await session.execute(insert(Person), persons[i:i+chunk_size])
        await session.commit()
    print(f"Seeded {len(persons)} Persons.")

    # Fetch valid hospital IDs or seed default ones if none exist
    from sqlalchemy import select
    async with db_session() as session:
        hospitals_res = await session.execute(select(Hospital.id))
        valid_hospital_ids = [h[0] for h in hospitals_res.all()]

    if not valid_hospital_ids:
        print("No hospitals found. Seeding default hospitals...")
        demo_hospitals = [
            {"id": "10000000-0000-0000-0000-000000000001", "name": "Mumbai Thalassemia Foundation", "city": "mumbai", "lat": 19.0760, "lng": 72.8777, "nabh_accredited": True},
            {"id": "10000000-0000-0000-0000-000000000002", "name": "Delhi Blood Bank Center", "city": "delhi", "lat": 28.6139, "lng": 77.2090, "nabh_accredited": True},
            {"id": "10000000-0000-0000-0000-000000000003", "name": "Bengaluru Thal Care", "city": "bengaluru", "lat": 12.9716, "lng": 77.5946, "nabh_accredited": True},
            {"id": "10000000-0000-0000-0000-000000000004", "name": "Chennai Blood Warriors Hub", "city": "chennai", "lat": 13.0827, "lng": 80.2707, "nabh_accredited": True},
            {"id": "10000000-0000-0000-0000-000000000005", "name": "Hyderabad Thal Center", "city": "hyderabad", "lat": 17.3850, "lng": 78.4867, "nabh_accredited": False},
            {"id": "10000000-0000-0000-0000-000000000006", "name": "Pune Blood Bridge", "city": "pune", "lat": 18.5204, "lng": 73.8567, "nabh_accredited": True},
            {"id": "10000000-0000-0000-0000-000000000007", "name": "Ahmedabad Thal Foundation", "city": "ahmedabad", "lat": 23.0225, "lng": 72.5714, "nabh_accredited": False},
            {"id": "10000000-0000-0000-0000-000000000008", "name": "Kolkata Blood Warriors", "city": "kolkata", "lat": 22.5726, "lng": 88.3639, "nabh_accredited": True}
        ]
        async with db_session() as session:
            await session.execute(insert(Hospital), demo_hospitals)
            await session.commit()
        valid_hospital_ids = [h["id"] for h in demo_hospitals]

    # 2. Load Patients
    print("Seeding Patients...")
    patients = []
    with open(os.path.join(data_dir, "patients.jsonl"), "r", encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            h_id = item["hospital_id"]
            if h_id not in valid_hospital_ids:
                h_id = random.choice(valid_hospital_ids)
            patients.append({
                "id": item["id"],
                "person_id": item["person_id"],
                "age": item["age"],
                "weight_kg": item["weight_kg"],
                "splenomegaly": item["splenomegaly"],
                "chelation_dose": item["chelation_dose"],
                "hospital_id": h_id,
                "thalassemia_type": item["thalassemia_type"],
                "transfusion_interval_days": item["transfusion_interval_days"],
                "created_at": parse_dt(item.get("created_at"))
            })

    async with db_session() as session:
        await session.execute(insert(Patient), patients)
        await session.commit()
    print(f"Seeded {len(patients)} Patients.")

    # 3. Load Donors
    print("Seeding Donors...")
    donors = []
    with open(os.path.join(data_dir, "donors.jsonl"), "r", encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            donors.append({
                "id": item["id"],
                "person_id": item["person_id"],
                "karma_score": item["karma_score"],
                "lifetime_donations": item["lifetime_donations"],
                "account_age_days": item["account_age_days"],
                "last_donation_at": parse_dt(item.get("last_donation_at")),
                "next_eligible_at": parse_dt(item.get("next_eligible_at")),
                "verified": item["verified"],
                "created_at": parse_dt(item.get("created_at"))
            })

    async with db_session() as session:
        for i in range(0, len(donors), chunk_size):
            await session.execute(insert(Donor), donors[i:i+chunk_size])
        await session.commit()
    print(f"Seeded {len(donors)} Donors.")

    # 4. Load Antigen Profiles
    print("Seeding Antigen Profiles...")
    profiles = []
    with open(os.path.join(data_dir, "antigen_profiles.jsonl"), "r", encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            profiles.append({
                "id": item["id"],
                "person_id": item["person_id"],
                "abo": item["abo"],
                "rh_d": item["rh_d"],
                "rh_c": item.get("rh_c", True),
                "rh_C": item.get("rh_C", False),
                "rh_e": item.get("rh_e", True),
                "rh_E": item.get("rh_E", False),
                "kell_k": item.get("kell_k", True),
                "kell_K": item.get("kell_K", False),
                "duffy_fya": item.get("duffy_fya", True),
                "duffy_fyb": item.get("duffy_fyb", False),
                "kidd_jka": item.get("kidd_jka", True),
                "kidd_jkb": item.get("kidd_jkb", True),
                "mns_M": item.get("mns_M", True),
                "mns_N": item.get("mns_N", False),
                "mns_S": item.get("mns_S", False),
                "mns_s": item.get("mns_s", True),
                "source": item.get("source", "serological"),
                "genotyped_at": parse_dt(item.get("genotyped_at")),
                "created_at": parse_dt(item.get("created_at"))
            })

    async with db_session() as session:
        for i in range(0, len(profiles), chunk_size):
            await session.execute(insert(AntigenProfile), profiles[i:i+chunk_size])
        await session.commit()
    print(f"Seeded {len(profiles)} Antigen Profiles.")

    # 5. Load Transfusion Events
    print("Seeding Transfusion Events...")
    events = []
    with open(os.path.join(data_dir, "transfusion_events.jsonl"), "r", encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            h_id = item["hospital_id"]
            if h_id not in valid_hospital_ids:
                h_id = random.choice(valid_hospital_ids)
            events.append({
                "id": item["id"],
                "patient_id": item["patient_id"],
                "donor_id": item["donor_id"],
                "units": item["units"],
                "hb_pre": item["hb_pre"],
                "hb_post": item["hb_post"],
                "days_since_last": item["days_since_last"],
                "hospital_id": h_id,
                "outcome": item["outcome"],
                "transfused_at": parse_dt(item["transfused_at"])
            })

    async with db_session() as session:
        for i in range(0, len(events), chunk_size):
            await session.execute(insert(TransfusionEvent), events[i:i+chunk_size])
        await session.commit()
    print(f"Seeded {len(events)} Transfusion Events.")

    # 6. Load Donor Signals
    print("Seeding Donor Signals (this might take a few moments)...")
    signals = []
    with open(os.path.join(data_dir, "donor_signals.jsonl"), "r", encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            signals.append({
                "id": item["id"],
                "donor_id": item["donor_id"],
                "signal_type": item["signal_type"],
                "value": json.loads(item["value"]) if isinstance(item["value"], str) else item["value"],
                "ts": parse_dt(item["ts"])
            })

    async with db_session() as session:
        for i in range(0, len(signals), chunk_size):
            await session.execute(insert(DonorSignal), signals[i:i+chunk_size])
        await session.commit()
    print(f"Seeded {len(signals)} Donor Signals.")

    # 7. Create Guardian Circles & Transfusion Requests for Demo
    # We will match some active donors to patients as circles and create some demo requests
    print("Generating Guardian Circles and Transfusion Requests...")
    async with db_session() as session:
        # Match donors to patients for circles
        for patient in patients[:20]:
            patient_abo = next((p["abo"] for p in profiles if p["person_id"] == patient["person_id"]), "O")
            patient_rh = next((p["rh_d"] for p in profiles if p["person_id"] == patient["person_id"]), True)
            
            # Find compatible donors
            compat_donors = [d for d in donors[:50] if next((p["abo"] for p in profiles if p["person_id"] == d["person_id"]), "O") == patient_abo]
            
            for idx, d in enumerate(compat_donors[:5]):
                gc = GuardianCircle(
                    patient_id=patient["id"],
                    donor_id=d["id"],
                    compatibility_score=0.92 + random.uniform(0.01, 0.07),
                    antigen_mismatches=0,
                    rank_in_circle=idx + 1,
                    status="active" if idx < 4 else "at_risk",
                    churn_risk=0.12 if idx < 4 else 0.74,
                    last_donation_at=d["last_donation_at"]
                )
                session.add(gc)

        # Add open transfusion requests
        for patient in patients[:5]:
            req = TransfusionRequest(
                patient_id=patient["id"],
                hospital_id=patient["hospital_id"],
                urgency=random.choice(["urgent", "critical"]),
                units_needed=random.randint(1, 2),
                status="open",
                hb_at_request=7.4
            )
            session.add(req)
            
        await session.commit()
    print("Seeded Guardian Circles and Transfusion Requests.")

    # 8. Seed Blood Inventory
    print("Seeding Blood Inventory...")
    async with db_session() as session:
        hospitals_res = await session.execute(Hospital.__table__.select())
        hospital_ids = [h[0] for h in hospitals_res.all()]
        
        abos = ["A", "B", "AB", "O"]
        rhs = [True, False]
        
        inventory_items = []
        for hid in hospital_ids:
            for abo in abos:
                for rh in rhs:
                    inventory_items.append({
                        "hospital_id": hid,
                        "abo": abo,
                        "rh_d": rh,
                        "units": random.randint(5, 45)
                    })
        await session.execute(insert(BloodInventory), inventory_items)
        await session.commit()
    print(f"Seeded {len(inventory_items)} Blood Inventory records.")

    print("\nDatabase fully seeded from JSONL seed files!")

if __name__ == "__main__":
    asyncio.run(seed_from_jsonl())
