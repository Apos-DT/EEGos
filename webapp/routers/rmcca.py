"""RMCCA-AE paper reproduction API."""
from fastapi import APIRouter, HTTPException

from ..common import job_payload
from ..config import SEED_IV_DIR
from ..integrations.rmcca import run_rmcca
from ..jobs import manager
from ..schemas import RMCCARequest

router = APIRouter()


@router.post("/api/integrations/rmcca/run")
async def api_rmcca_run(payload: RMCCARequest):
    if not payload.synthetic:
        for name in ("eeg_feature_smooth", "eye_feature_smooth"):
            if not (SEED_IV_DIR / name).is_dir():
                raise HTTPException(422, detail=f"SEED-IV 缺少 {name}；请配置 EEG_SEED_IV_DIR。")
    elif (payload.session not in (None, 1) or
          payload.target_subject not in (None, "S01", "S02", "S03")):
        raise HTTPException(422, detail="合成验收仅包含 Session 1 和 S01–S03。")
    params = payload.model_dump()
    job = manager.submit("external_reproduction",
                         f"RMCCA-AE · {payload.variant} · {payload.setting}",
                         lambda item: run_rmcca(item, params), params)
    return {"job": job_payload(job)}
