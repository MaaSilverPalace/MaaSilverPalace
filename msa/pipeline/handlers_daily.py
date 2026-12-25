"""MaaFramework Pipeline callbacks for free daily reward tasks (mail, sign, estate).

Callback implementations live in `handlers_daily_mail`, `handlers_daily_sign`,
and `handlers_daily_estate`; this module assembles them for registration.
"""

from __future__ import annotations

from .actions import CallbackRegistry
from .daily_common import _return_home_if_needed
from .handlers_daily_estate import (
    _android_open_estate,
    _estate_blocked,
    _estate_check_only,
    _estate_claim,
    _estate_leave,
    _estate_state,
    _estate_timeout,
    _pc_open_estate,
)
from .handlers_daily_mail import (
    _android_open_mail,
    _mail_blocked,
    _mail_claim,
    _mail_claim_poll,
    _mail_claim_settled,
    _mail_claim_state,
    _mail_claim_timeout,
    _mail_dismiss_award,
    _mail_state,
    _mail_timeout,
    _pc_open_mail,
    _prepare_mail_claim,
    _record_mail,
)
from .handlers_daily_sign import (
    _android_open_sign,
    _pc_open_sign,
    _record_sign,
    _sign_after_ready,
    _sign_blocked,
    _sign_claim_event,
    _sign_claim_poll,
    _sign_claim_settled,
    _sign_claim_state,
    _sign_claim_timeout,
    _sign_dismiss_award,
    _sign_dismiss_showcase,
    _sign_evaluate_check_only,
    _sign_event_status,
    _sign_fortnight_flip,
    _sign_init,
    _sign_loop_state,
    _sign_mark_done,
    _sign_select_event,
    _sign_state,
    _sign_timeout,
    _sign_unclear,
)

__all__ = ["register"]


def register(registry: CallbackRegistry) -> None:
    """Register all free daily reward (mail, sign, estate) pipeline callbacks."""
    # Recognitions
    registry.register_recognition("Daily_MailState", _mail_state)
    registry.register_recognition("Daily_MailClaimState", _mail_claim_state)
    registry.register_recognition("Daily_SignState", _sign_state)
    registry.register_recognition("Daily_SignLoopState", _sign_loop_state)
    registry.register_recognition("Daily_SignEventStatus", _sign_event_status)
    registry.register_recognition("Daily_SignClaimState", _sign_claim_state)
    registry.register_recognition("Daily_EstateState", _estate_state)

    # Shared actions
    registry.register_action("Daily_ReturnHome", _return_home_if_needed)

    # Mail actions
    registry.register_action("PC_OpenMail", _pc_open_mail)
    registry.register_action("Android_OpenMail", _android_open_mail)
    registry.register_action("Daily_MailBlocked", _mail_blocked)
    registry.register_action("Daily_MailTimeout", _mail_timeout)
    registry.register_action("Daily_RecordMail", _record_mail)
    registry.register_action("Daily_PrepareMailClaim", _prepare_mail_claim)
    registry.register_action("Daily_MailClaim", _mail_claim)
    registry.register_action("Daily_MailDismissAward", _mail_dismiss_award)
    registry.register_action("Daily_MailClaimSettled", _mail_claim_settled)
    registry.register_action("Daily_MailClaimTimeout", _mail_claim_timeout)
    registry.register_action("Daily_MailClaimPoll", _mail_claim_poll)

    # Sign actions
    registry.register_action("PC_OpenSign", _pc_open_sign)
    registry.register_action("Android_OpenSign", _android_open_sign)
    registry.register_action("Daily_SignInit", _sign_init)
    registry.register_action("Daily_SignBlocked", _sign_blocked)
    registry.register_action("Daily_SignTimeout", _sign_timeout)
    registry.register_action("Daily_SignAfterReady", _sign_after_ready)
    registry.register_action("Daily_SignSelectEvent", _sign_select_event)
    registry.register_action("Daily_SignFortnightFlip", _sign_fortnight_flip)
    registry.register_action("Daily_SignEvaluateCheckOnly", _sign_evaluate_check_only)
    registry.register_action("Daily_SignMarkDone", _sign_mark_done)
    registry.register_action("Daily_SignClaimEvent", _sign_claim_event)
    registry.register_action("Daily_SignUnclear", _sign_unclear)
    registry.register_action("Daily_SignDismissShowcase", _sign_dismiss_showcase)
    registry.register_action("Daily_SignDismissAward", _sign_dismiss_award)
    registry.register_action("Daily_SignClaimSettled", _sign_claim_settled)
    registry.register_action("Daily_SignClaimTimeout", _sign_claim_timeout)
    registry.register_action("Daily_SignClaimPoll", _sign_claim_poll)
    registry.register_action("Daily_RecordSign", _record_sign)

    # Estate actions
    registry.register_action("PC_OpenEstate", _pc_open_estate)
    registry.register_action("Android_OpenEstate", _android_open_estate)
    registry.register_action("Daily_EstateBlocked", _estate_blocked)
    registry.register_action("Daily_EstateTimeout", _estate_timeout)
    registry.register_action("Daily_EstateCheckOnly", _estate_check_only)
    registry.register_action("Daily_EstateClaim", _estate_claim)
    registry.register_action("Daily_EstateLeave", _estate_leave)
