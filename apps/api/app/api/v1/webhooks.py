from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import AdminUser
from app.core.config import get_settings
from app.core.ratelimit import rate_limit
from app.schemas import (
    WebhookDeliveryOut,
    WebhookStatusOut,
    WebhookTargetOut,
    WebhookTestResponse,
)
from app.services import webhooks

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

EVENTS = [
    webhooks.EVENT_RISK_CREATED,
    webhooks.EVENT_APPROVAL_DECIDED,
    webhooks.EVENT_PIPELINE_COMPLETED,
]


@router.get("/status", response_model=WebhookStatusOut)
async def webhook_status(_user: AdminUser) -> WebhookStatusOut:
    settings = get_settings()
    return WebhookStatusOut(
        enabled=settings.webhooks_enabled,
        signed=bool(settings.webhook_secret),
        targets=[
            WebhookTargetOut(target=webhooks.redact_url(url)) for url in settings.webhook_url_list
        ],
        events=EVENTS,
    )


@router.post(
    "/test",
    response_model=WebhookTestResponse,
    dependencies=[Depends(rate_limit("webhook-test", "auth"))],
)
async def send_test_webhook(user: AdminUser) -> WebhookTestResponse:
    """Send one ``webhook.test`` event to every target and report each outcome.

    Unlike event deliveries this waits for the result so the admin sees it, and
    it makes a single attempt per target to keep the request short.
    """
    settings = get_settings()
    if not settings.webhooks_enabled:
        return WebhookTestResponse(enabled=False, results=[])
    payload = webhooks.build_test_event(user, settings)
    results = await webhooks.deliver_all(payload, settings=settings, max_attempts=1)
    return WebhookTestResponse(
        enabled=True,
        delivery_id=str(payload["id"]),
        results=[
            WebhookDeliveryOut(
                target=result.target,
                outcome=result.outcome,
                ok=result.ok,
                attempts=result.attempts,
                status_code=result.status_code,
                error=result.error,
            )
            for result in results
        ],
    )
