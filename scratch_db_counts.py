import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select, func
import sys
import os

sys.path.insert(0, os.path.abspath("backend"))
from backend.shared.models import Patient, Donor, TransfusionRequest, TransfusionEvent, GuardianCircle

DATABASE_URL = "postgresql+asyncpg://postgres:valblood_dev@localhost/valblood"

async def main():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        p_count = (await session.execute(select(func.count()).select_from(Patient))).scalar()
        d_count = (await session.execute(select(func.count()).select_from(Donor))).scalar()
        tr_count = (await session.execute(select(func.count()).select_from(TransfusionRequest))).scalar()
        tr_open_count = (await session.execute(select(func.count()).select_from(TransfusionRequest).where(TransfusionRequest.status == "open"))).scalar()
        te_count = (await session.execute(select(func.count()).select_from(TransfusionEvent))).scalar()
        gc_count = (await session.execute(select(func.count()).select_from(GuardianCircle))).scalar()
        print(f"Patients: {p_count}")
        print(f"Donors: {d_count}")
        print(f"TransfusionRequests: {tr_count} (Open: {tr_open_count})")
        print(f"TransfusionEvents: {te_count}")
        print(f"GuardianCircles: {gc_count}")
    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
