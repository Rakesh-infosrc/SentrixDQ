from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from app.domain.slo_models import SLOConfig, SLOStatus
from app.core.container import get_app_repository
from app.services.platform.memory_observability_stores import slo_store


class SLOService:
    def get_or_default_config(self, app_id: str) -> SLOConfig:
        cfg = slo_store.get_config(app_id)
        if cfg:
            return cfg
        now = datetime.now(timezone.utc)
        return SLOConfig(
            slo_id=f"slo_default_{app_id}",
            name="Default DQ SLO",
            description="Default SLO derived from application health score until explicit DQ SLOs are configured.",
            app_id=app_id,
            target_pct=99.5,
            dq_health_signal_field="health_score",
            window="30d",
            created_at=now,
            updated_at=now,
        )

    def compute_status(self, *, app_id: str, window: str = "30d", persist: bool = True) -> SLOStatus:
        cfg = self.get_or_default_config(app_id)
        app = get_app_repository().get_app(app_id)
        current_pct = float(getattr(app, "health_score", 100.0) if app else 100.0)
        target = float(cfg.target_pct or 99.5)
        error_budget_total = max(0.0, 100.0 - target)
        error_budget_burned = max(0.0, target - current_pct)
        error_budget_remaining = max(0.0, error_budget_total - error_budget_burned)

        if error_budget_remaining <= 0 and current_pct < target:
            state = "EXHAUSTED"
        elif error_budget_burned >= (error_budget_total * 0.5) and current_pct < target:
            state = "AT_RISK"
        else:
            state = "OK"

        status = SLOStatus(
            app_id=app_id,
            slo_id=cfg.slo_id,
            window=window,
            generated_at=datetime.now(timezone.utc),
            target_pct=target,
            current_pct=round(current_pct, 2),
            error_budget_total=round(error_budget_total, 2),
            error_budget_burned=round(error_budget_burned, 2),
            error_budget_remaining=round(error_budget_remaining, 2),
            slo_state=state,
        )
        if persist:
            slo_store.upsert_status(status)
        return status

    def get_status(self, *, app_id: str, window: str = "30d", force: bool = False) -> SLOStatus:
        if not force:
            cached = slo_store.get_status(app_id, window)
            if cached:
                return cached
        return self.compute_status(app_id=app_id, window=window, persist=True)


slo_service = SLOService()

