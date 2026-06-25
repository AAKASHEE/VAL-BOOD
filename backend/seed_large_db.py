import os
import sys
import asyncio
import uuid
import random
from datetime import datetime, timedelta

# Force database URL for seed script if running locally vs in docker
os.environ["DATABASE_URL"] = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:valblood_dev@localhost:5432/valblood")

# Add backend directory to sys.path so we can import from shared
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shared.db import db_session
from shared.models import Person, Donor, AntigenProfile
from sqlalchemy import insert

async def seed_large():
    print("Starting large scale donor seeding...")
    
    # We will generate batches of 10,000 donors
    batch_size = 10000
    total_to_add = 100000
    batches = total_to_add // batch_size
    
    cities = ["hyderabad", "mumbai", "delhi", "bangalore", "chennai", "pune", "kolkata"]
    languages = ["hi", "en", "te", "ta", "kn", "gu"]
    abo_groups = ["O", "A", "B", "AB"]
    
    phone_base = 9100000000
    
    for b in range(batches):
        print(f"Generating batch {b+1}/{batches}...")
        persons_batch = []
        donors_batch = []
        antigen_batch = []
        
        now = datetime.utcnow()
        
        for i in range(batch_size):
            idx = b * batch_size + i
            phone = f"+91{phone_base + idx}"
            person_id = str(uuid.uuid4())
            donor_id = str(uuid.uuid4())
            
            # Person data
            persons_batch.append({
                "id": person_id,
                "role": "donor",
                "name": f"Donor_Large_{idx}",
                "phone": phone,
                "language": random.choice(languages),
                "city": random.choice(cities),
                "created_at": now - timedelta(days=random.randint(30, 730)),
            })
            
            # Donor data
            donations = random.randint(0, 45)
            last_don = now - timedelta(days=random.randint(10, 300)) if donations > 0 else None
            donors_batch.append({
                "id": donor_id,
                "person_id": person_id,
                "karma_score": donations * 10,
                "lifetime_donations": donations,
                "account_age_days": random.randint(30, 730),
                "last_donation_at": last_don,
                "next_eligible_at": last_don + timedelta(days=56) if last_don else None,
                "verified": True,
                "created_at": now - timedelta(days=random.randint(30, 730)),
            })
            
            # Antigen profile
            antigen_batch.append({
                "id": str(uuid.uuid4()),
                "person_id": person_id,
                "abo": random.choice(abo_groups),
                "rh_d": random.choice([True, False]),
                "rh_c": random.choice([True, False]),
                "rh_C": random.choice([True, False]),
                "rh_e": random.choice([True, False]),
                "rh_E": random.choice([True, False]),
                "kell_k": random.choice([True, False]),
                "kell_K": random.choice([True, False]),
                "duffy_fya": random.choice([True, False]),
                "duffy_fyb": random.choice([True, False]),
                "kidd_jka": random.choice([True, False]),
                "kidd_jkb": random.choice([True, False]),
                "mns_M": random.choice([True, False]),
                "mns_N": random.choice([True, False]),
                "mns_S": random.choice([True, False]),
                "mns_s": random.choice([True, False]),
                "source": "serological",
                "created_at": now,
            })
            
        print(f"Inserting batch {b+1} to DB...")
        async with db_session() as session:
            await session.execute(insert(Person), persons_batch)
            await session.execute(insert(Donor), donors_batch)
            await session.execute(insert(AntigenProfile), antigen_batch)
            
        print(f"Batch {b+1}/{batches} completed.")
        
    print("Seeding finished successfully!")

if __name__ == "__main__":
    asyncio.run(seed_large())
