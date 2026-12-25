"""Keep ``User.assigned_application_ids`` in sync with ``App.application_*_ids`` for RBAC inheritance."""

from __future__ import annotations

import logging
from typing import Iterable

from app.core.container import get_user_repository

logger = logging.getLogger(__name__)


def _all_user_ids(owners: Iterable[str] | None, members: Iterable[str] | None) -> set[str]:
    o = {str(x).strip() for x in (owners or []) if x and str(x).strip()}
    m = {str(x).strip() for x in (members or []) if x and str(x).strip()}
    return o | m


def sync_assigned_applications_for_app(
    app_id: str,
    old_owner_ids: Iterable[str] | None,
    old_member_ids: Iterable[str] | None,
    new_owner_ids: Iterable[str] | None,
    new_member_ids: Iterable[str] | None,
) -> None:
    """
    Diff old vs new combined membership and update each user's ``assigned_application_ids``.

    Swallows per-user errors so one bad id does not fail the whole request.
    """
    old_all = _all_user_ids(old_owner_ids, old_member_ids)
    new_all = _all_user_ids(new_owner_ids, new_member_ids)
    for uid in new_all - old_all:
        try:
            get_user_repository().add_assigned_application(uid, app_id)
        except Exception as e:
            logger.warning("[application_member_sync] add app %s for user %s failed: %s", app_id, uid, e)
    for uid in old_all - new_all:
        try:
            get_user_repository().remove_assigned_application(uid, app_id)
        except Exception as e:
            logger.warning("[application_member_sync] remove app %s for user %s failed: %s", app_id, uid, e)


def sync_application_member_ids_for_user(
    user_id: str,
    old_assigned_app_ids: Iterable[str] | None,
    new_assigned_app_ids: Iterable[str] | None,
) -> None:
    """
    When ``User.assigned_application_ids`` changes (e.g. from User Management), mirror into each
    application's ``application_member_ids`` so application roster APIs stay consistent.
    """
    from app.core.container import get_app_repository

    apps = get_app_repository()

    uid = str(user_id or "").strip()
    if not uid:
        return
    old = {str(x).strip() for x in (old_assigned_app_ids or []) if x and str(x).strip()}
    new = {str(x).strip() for x in (new_assigned_app_ids or []) if x and str(x).strip()}
    for aid in new - old:
        try:
            if apps.get_app(aid):
                apps.add_application_member(aid, uid)
        except Exception as e:
            logger.warning("[application_member_sync] add user %s to app %s failed: %s", uid, aid, e)
    for aid in old - new:
        try:
            if apps.get_app(aid):
                apps.remove_application_member(aid, uid)
        except Exception as e:
            logger.warning("[application_member_sync] remove user %s from app %s failed: %s", uid, aid, e)
