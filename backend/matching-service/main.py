"""
RakSetu Matching Service
- 12-antigen compatibility scoring
- Guardian Circle management
- GNN-based donor ranking
"""
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from datetime import datetime
import uuid

# Load secrets from SSM Parameter Store before initializing anything else
from shared.ssm_loader import load_ssm_parameters
load_ssm_parameters()

from shared.db import get_db, init_db
from shared.models import (
    Patient, Donor, Person, AntigenProfile,
    GuardianCircle, TransfusionRequest

)
from shared.schemas import (
    TransfusionRequestIn, TransfusionRequestOut,
    GuardianCircleOut, DonorMatchResult, CompatibilityResult,
    Urgency, DonorStatus, Language
)
from compatibility import compute_compatibility, to_antigen_dataclass, AntigenDataclass, ABO_COMPATIBLE, TOTAL_WEIGHT
from guardian_circle import GuardianCircleManager
from gnn_model import GNNRanker

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("matching-service")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    app.state.gnn   = GNNRanker()
    app.state.gc_mgr = GuardianCircleManager()
    logger.info("Matching service started")
    yield


app = FastAPI(title="VAL Blood Matching Service", version="1.0.0", lifespan=lifespan)


@app.post("/match/request", response_model=TransfusionRequestOut)
async def create_match_request(
    body: TransfusionRequestIn,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Core Phase 1 matching pipeline.
    1. Check/build guardian circle
    2. Rank circle donors (eligibility, low churn, compatibility)
    3. If urgent, notify top 3
    """
    # Check if patient exists
    p_result = await db.execute(select(Patient).where(Patient.id == body.patient_id))
    patient = p_result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    p_person = await db.execute(select(Person).where(Person.id == patient.person_id))
    patient_person = p_person.scalar_one_or_none()

    # Build circle if it doesn't exist or is empty
    gc_mgr = app.state.gc_mgr
    existing = await db.execute(
        select(GuardianCircle).where(GuardianCircle.patient_id == body.patient_id)
    )
    if not existing.all():
        gnn = app.state.gnn
        await gc_mgr.build_circle(body.patient_id, gnn, db)

    # Get available donors
    donors = await gc_mgr.get_available_donors(body.patient_id, body.urgency.value, db)

    # Insert request
    req_id = str(uuid.uuid4())
    req = TransfusionRequest(
        id=req_id,
        patient_id=body.patient_id,
        urgency=body.urgency.value,
        units_needed=body.units_needed,
        status="open",
    )
    db.add(req)
    await db.commit()

    # Trigger notifications asynchronously
    if body.urgency in [Urgency.critical, Urgency.urgent]:
        background_tasks.add_task(
            _trigger_notifications,
            request_id=req_id,
            donors=donors,
            urgency=body.urgency.value,
        )

    # Format return
    avg_compat = sum(d.compatibility.score for d in donors) / len(donors) if donors else 0.0
    at_risk = sum(1 for d in donors if d.churn_probability > 0.6)

    return TransfusionRequestOut(
        request_id=req_id,
        patient_name=patient_person.name if patient_person else "Unknown",
        status="open",
        urgency=body.urgency,
        units_needed=body.units_needed,
        circle_size=len(donors),
        avg_compatibility=round(avg_compat, 3),
        at_risk_count=at_risk,
        matched_donors=donors,
    )


@app.get("/guardian-circle/{patient_id}", response_model=GuardianCircleOut)
async def get_guardian_circle(
    patient_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get a patient's existing Guardian Circle."""
    p_result = await db.execute(select(Patient).where(Patient.id == patient_id))
    patient = p_result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    p_person = await db.execute(select(Person).where(Person.id == patient.person_id))
    patient_person = p_person.scalar_one_or_none()

    result = await db.execute(
        select(GuardianCircle, Donor, Person)
        .join(Donor, GuardianCircle.donor_id == Donor.id)
        .join(Person, Donor.person_id == Person.id)
        .where(GuardianCircle.patient_id == patient_id)
        .order_by(GuardianCircle.rank_in_circle.asc())
    )
    rows = result.all()

    now = datetime.utcnow()
    donors = []
    for gc, donor, person in rows:
        donors.append(DonorMatchResult(
            donor_id=donor.id,
            donor_name=person.name,
            phone=person.phone,
            language=Language(person.language),
            compatibility=CompatibilityResult(
                score=gc.compatibility_score,
                mismatches=[],
                mismatch_count=gc.antigen_mismatches,
                compatible=gc.antigen_mismatches == 0,
                risk_level=(
                    "safe" if gc.antigen_mismatches == 0
                    else "caution" if gc.antigen_mismatches <= 2
                    else "incompatible"
                ),
            ),
            churn_probability=gc.churn_risk,
            days_to_eligible=max(0, 56 - (
                (datetime.utcnow() - donor.last_donation_at).days
                if donor.last_donation_at else 999
            )),
            rank=gc.rank_in_circle,
            status=DonorStatus(gc.status),
        ))

    avg_compat = sum(d.compatibility.score for d in donors) / len(donors) if donors else 0.0
    at_risk = sum(1 for d in donors if d.churn_probability > 0.6)

    return GuardianCircleOut(
        patient_id=patient_id,
        patient_name=patient_person.name if patient_person else "Unknown",
        circle_size=len(donors),
        avg_compatibility=round(avg_compat, 3),
        at_risk_count=at_risk,
        donors=donors,
    )


import os

@app.post("/guardian-circle/build/{patient_id}")
async def build_guardian_circle(
    patient_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Build or rebuild a patient's Guardian Circle.
    Runs full GNN scoring across all verified donors.
    """
    # Always build the circle with the GNN!
    gc_mgr = app.state.gc_mgr
    gnn    = app.state.gnn
    result = await gc_mgr.build_circle(patient_id, gnn, db)

    # Refresh churn scores for the newly built circle immediately
    try:
        await refresh_churn_scores(db)
    except Exception as e:
        logger.error(f"Failed to refresh churn scores: {e}")

    return {"patient_id": patient_id, "circle_size": result, "status": "built"}


@app.post("/guardian-circle/refresh-churn")
async def refresh_churn_scores(db: AsyncSession = Depends(get_db)):
    """
    Refresh churn risk scores for all active Guardian Circle donors.
    Called daily by scheduler.
    """
    import httpx
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            "http://prediction-service:8002/churn/batch",
            timeout=60.0
        )
    predictions = resp.json().get("predictions", [])

    updated = 0
    for pred in predictions:
        await db.execute(
            GuardianCircle.__table__.update()
            .where(GuardianCircle.donor_id == pred["donor_id"])
            .values(churn_risk=pred["churn_probability"],
                    status=_risk_to_status(pred["churn_probability"]))
        )
        updated += 1

    await db.commit()
    return {"updated": updated}


def _risk_to_status(prob: float) -> str:
    if prob < 0.4:  return "active"
    if prob < 0.7:  return "at_risk"
    return "churned"


async def _trigger_notifications(request_id: str, donors: list, urgency: str):
    """Background task — calls notification service."""
    import httpx
    for donor in donors[:3]:   # notify top 3
        try:
            async with httpx.AsyncClient() as client:
                await client.post(
                    "http://notification-service:8003/notify/donor",
                    json={
                        "donor_id":  donor.donor_id,
                        "request_id": request_id,
                        "urgency":   urgency,
                        "language":  donor.language,
                    },
                    timeout=10.0,
                )
        except Exception as e:
            logger.error(f"Notification trigger failed for donor {donor.donor_id}: {e}")


@app.post("/match/search/{patient_id}")
async def search_compatible_donors(
    patient_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
):
    """
    Search and score all verified donors for a patient on the fly.
    Supports large-scale data searching with customizable top_n.
    """
    top_n = body.get("top_n", 10)
    urgency = body.get("urgency", "normal")

    # 1. Load patient antigen profile
    patient_result = await db.execute(
        select(AntigenProfile)
        .join(Patient, Patient.person_id == AntigenProfile.person_id)
        .where(Patient.id == patient_id)
    )
    patient_profile = patient_result.scalar_one_or_none()
    if not patient_profile:
        raise HTTPException(status_code=404, detail=f"No antigen profile for patient {patient_id}")

    patient_ag = to_antigen_dataclass(patient_profile)
    allowed_abos = ABO_COMPATIBLE.get(patient_ag.abo, ["O"])

    # 2. Load all verified donors with profiles (optimized: select only needed columns & filter ABO in DB)
    donor_result = await db.execute(
        select(
            Donor.id,
            Person.name,
            Person.phone,
            Person.language,
            AntigenProfile.abo,
            AntigenProfile.rh_d,
            AntigenProfile.rh_c,
            AntigenProfile.rh_C,
            AntigenProfile.rh_e,
            AntigenProfile.rh_E,
            AntigenProfile.kell_k,
            AntigenProfile.kell_K,
            AntigenProfile.duffy_fya,
            AntigenProfile.duffy_fyb,
            AntigenProfile.kidd_jka,
            AntigenProfile.kidd_jkb,
            AntigenProfile.mns_M,
            AntigenProfile.mns_N,
            AntigenProfile.mns_S,
            AntigenProfile.mns_s
        )
        .join(Person, Donor.person_id == Person.id)
        .join(AntigenProfile, AntigenProfile.person_id == Person.id)
        .where(
            and_(
                Donor.verified == True,
                AntigenProfile.abo.in_(allowed_abos)
            )
        )
        .order_by(Donor.lifetime_donations.desc())
    )
    donor_rows = donor_result.all()

    # Pre-cache patient profile boolean values for fast CPU matching without attributes lookup
    p_rh_d = patient_ag.rh_d
    p_rh_C = patient_ag.rh_C
    p_rh_c = patient_ag.rh_c
    p_rh_E = patient_ag.rh_E
    p_rh_e = patient_ag.rh_e
    p_kell_K = patient_ag.kell_K
    p_kell_k = patient_ag.kell_k
    p_duffy_fya = patient_ag.duffy_fya
    p_duffy_fyb = patient_ag.duffy_fyb
    p_kidd_jka = patient_ag.kidd_jka
    p_kidd_jkb = patient_ag.kidd_jkb
    p_mns_M = patient_ag.mns_M
    p_mns_N = patient_ag.mns_N
    p_mns_S = patient_ag.mns_S
    p_mns_s = patient_ag.mns_s

    # 3. Score all donors
    ranked = []
    for row in donor_rows:
        (
            d_id, p_name, p_phone, p_language,
            ap_abo, ap_rh_d, ap_rh_c, ap_rh_C, ap_rh_e, ap_rh_E,
            ap_kell_k, ap_kell_K, ap_duffy_fya, ap_duffy_fyb,
            ap_kidd_jka, ap_kidd_jkb, ap_mns_M, ap_mns_N, ap_mns_S, ap_mns_s
        ) = row

        penalty = 0.0
        mismatch_count = 0
        
        # Fast inlined matching checks for the 15 minor blood antigen systems
        if ap_rh_d and not p_rh_d:
            penalty += 0.95
            mismatch_count += 1
        if ap_rh_C and not p_rh_C:
            penalty += 0.75
            mismatch_count += 1
        if ap_rh_c and not p_rh_c:
            penalty += 0.75
            mismatch_count += 1
        if ap_rh_E and not p_rh_E:
            penalty += 0.70
            mismatch_count += 1
        if ap_rh_e and not p_rh_e:
            penalty += 0.65
            mismatch_count += 1
        if ap_kell_K and not p_kell_K:
            penalty += 0.85
            mismatch_count += 1
        if ap_kell_k and not p_kell_k:
            penalty += 0.30
            mismatch_count += 1
        if ap_duffy_fya and not p_duffy_fya:
            penalty += 0.60
            mismatch_count += 1
        if ap_duffy_fyb and not p_duffy_fyb:
            penalty += 0.55
            mismatch_count += 1
        if ap_kidd_jka and not p_kidd_jka:
            penalty += 0.55
            mismatch_count += 1
        if ap_kidd_jkb and not p_kidd_jkb:
            penalty += 0.50
            mismatch_count += 1
        if ap_mns_M and not p_mns_M:
            penalty += 0.25
            mismatch_count += 1
        if ap_mns_N and not p_mns_N:
            penalty += 0.20
            mismatch_count += 1
        if ap_mns_S and not p_mns_S:
            penalty += 0.45
            mismatch_count += 1
        if ap_mns_s and not p_mns_s:
            penalty += 0.40
            mismatch_count += 1

        score = max(0.0, round(1.0 - (penalty / TOTAL_WEIGHT), 4))
        
        ranked.append({
            "donor_id": d_id,
            "donor_name": p_name,
            "phone": p_phone,
            "language": p_language,
            "compat_score": score,
            "mismatch_count": mismatch_count,
            "status": "active"
        })

    # Sort by compatibility score descending
    ranked.sort(key=lambda x: x["compat_score"], reverse=True)

    # 4. Fetch churn probabilities in batch from prediction-service
    try:
        import httpx
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "http://prediction-service:8002/churn/batch",
                timeout=60.0
            )
        predictions = resp.json().get("predictions", [])
        churn_map = {p["donor_id"]: p["churn_probability"] for p in predictions}
    except Exception as e:
        logger.error(f"Failed to fetch churn scores in search: {e}")
        churn_map = {}

    top_donors = []
    for idx, item in enumerate(ranked[:top_n], start=1):
        top_donors.append({
            "rank": idx,
            "donor_id": item["donor_id"],
            "name": item["donor_name"],
            "compat_score": item["compat_score"],
            "churn_risk": churn_map.get(item["donor_id"], 0.0),
            "language": item["language"],
            "phone": item["phone"],
            "status": item["status"]
        })

    return {
        "status": "success",
        "donors": top_donors,
        "total_matched": len(ranked)
    }


@app.get("/health")
async def health():
    return {"status": "ok", "service": "matching-service"}
