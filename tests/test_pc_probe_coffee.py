"""Synthetic PC peak-exit sequences. Never attach to a game or spend a ticket."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from msa.flow import Manual
from tests.test_pc_cafe import pc_result
from tests.test_pc_layout import page
from tools.pc_probe_coffee import exit_peak


def replay(*frames):
    remaining = iter(frames)
    taps = []

    def screenshot():
        return next(remaining, frames[-1])

    runner = SimpleNamespace(
        device=SimpleNamespace(screenshot=screenshot, tap=lambda x, y: taps.append((x, y))),
        vision=SimpleNamespace(read=lambda frame: frame),
        wait=lambda seconds: None,
        log=lambda text: None,
    )
    return runner, taps


def paused(dx=0):
    return page(
        ("暂停中", 119, 58), ("继续制作", 128, 597), ("退出经营", 128 + dx, 657),
    )


def confirmation(dx=0, *extra):
    # The PC client shows the daily wording even when ending a peak round.
    return page(
        ("结束经营", 640, 277), ("是否结束当前的日常营业关卡?", 636, 351),
        ("取消", 525, 425), ("确认", 754 + dx, 425), *extra,
    )


def score(amount=120, count=1, dx=0):
    return page(
        ("营业完成" if amount >= 500 else "营业失败", 639, 132),
        ("经营评分", 638, 326), (str(amount), 639, 355),
        ("完成订单数量", 482, 433), (str(count), 481, 463),
        ("完成时间", 789, 433), ("0:12", 791, 464),
        ("点击空白处继续", 639 + dx, 668),
    )


def failed(dx=0):
    return page(
        ("营业失败", 639, 132), ("获得道具", 640, 281), ("0", 640, 411),
        ("营业失败，确认后退出", 639, 441),
        ("重新挑战", 809, 658), ("退出", 469 + dx, 658),
    )


def test_resume_paused_waits_out_animation_and_uses_latest_positions_once():
    runner, taps = replay(
        paused(-2), page(), paused(), paused(2),
        paused(), paused(),  # Lingering menu after tapping exit.
        confirmation(-2), replace(confirmation(), transition=True),
        confirmation(), confirmation(2), confirmation(), confirmation(),
        score(), score(dx=2), score(), score(),
        failed(), failed(2),
    )
    exit_peak(runner, revenue=120, orders=1, resume=True)
    assert taps == [(130, 657), (756, 425), (641, 668), (471, 658)]


@pytest.mark.parametrize("start", ["confirm", "score", "receipt"])
def test_resume_failure_never_repeats_a_completed_step(start):
    frames = [confirmation(), score(), failed()]
    actions = [(754, 425), (639, 668), (469, 658)]
    index = ["confirm", "score", "receipt"].index(start)
    runner, taps = replay(*(v for v in frames[index:] for _ in range(2)))
    exit_peak(runner, revenue=120, orders=1, resume=True)
    assert taps == actions[index:]


def test_success_stops_at_reward_choice_without_claim_skip_or_retry():
    card = score(600, 5)
    reward = pc_result(2, "1/1", have=7)
    runner, taps = replay(card, card, reward, reward)
    exit_peak(runner, revenue=600, orders=5, resume=True)
    assert taps == [(639, 668)]


def test_lingering_dialog_cannot_resubmit_confirmation():
    runner, taps = replay(confirmation())
    with pytest.raises(Manual):
        exit_peak(runner, revenue=120, orders=1, resume=True)
    assert taps == [(754, 425)]


def test_continuously_unstable_confirmation_is_never_tapped():
    runner, taps = replay(*([confirmation(-8), confirmation(8)] * 20), page())
    with pytest.raises(Manual):
        exit_peak(runner, revenue=120, orders=1, resume=True)
    assert taps == []


@pytest.mark.parametrize(
    ("first", "changed"),
    [
        (confirmation(), confirmation(0, ("消耗2行程", 647, 388))),
        (failed(), replace(failed(), hits=[*failed().hits, *page(("领取奖励", 866, 657)).hits])),
        (score(), score(count=2)),
        (score(), score(amount=240)),
    ],
    ids=["additional-cost", "claim-on-failure", "different-order-count", "different-revenue"],
)
def test_conflicting_second_frame_stops_before_input(first, changed):
    runner, taps = replay(first, changed)
    with pytest.raises(Manual):
        exit_peak(runner, revenue=120, orders=1, resume=True)
    assert taps == []
