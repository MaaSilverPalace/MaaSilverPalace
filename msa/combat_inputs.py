"""Choose and send one action from a verified live battle frame."""

from __future__ import annotations

from contextlib import nullcontext

from . import profiling, roles
from .combat_progress import FightProgress
from .flow import Manual
from .party import Party
from .rotation import WAIT, Rotation
from .states import State
from .viewport import ScreenDevice, StaleFrame


class FightInputs:
    def __init__(self, runner, settings, progress: FightProgress, rotation: Rotation, party: Party):
        self.runner = runner
        self.settings = settings
        self.progress = progress
        self.rotation = rotation
        self.party = party
        self.next_frame = self.next_input = self.next_basic = progress.start
        self.active_since = None
        self.last_role = ""
        self.counts = {"普攻": 0, "技能": 0, "绝技": 0}

    def interrupt(self):
        self.party.interrupt()
        self.rotation.interrupt()

    def resume(self, now, *, same_fighter):
        # An ultimate can hide the HUD for five seconds without changing the
        # active member. Keep only the timer, never old candidate evidence.
        team = self.party
        keep = same_fighter and team.requested is None and team.down is None
        last = team.last_switch if keep else now - self.active_since
        self.party = Party(last_switch=last, next_slot=team.next_slot)
        self.rotation.interrupt()
        self.last_role = ""

    def ready(self, hud, now):
        # Loading time must not count against the first rotation.
        if self.active_since is None:
            self.active_since = now
        status = self.party.observe(hud.hp, now - self.active_since)
        if status == "timeout":
            raise Manual("未能确认下一名角色上场，已停止战斗输入")
        if status == "wait":
            self.rotation.interrupt()
            self.runner.report(State("battle_switch", "等待下一名角色上场", "wait"))
            self.runner.wait(0.16)
            return False
        if status == "changed":
            self.rotation.interrupt()
            self.last_role = ""
            self.runner.log("已识别新上场角色 · 生命 " + hud.hp + " · 重新判断技能")
        return True

    def act(self, frame, controls):
        runner = self.runner
        settings = self.settings
        pc = self.progress.pc
        hud = frame.hud
        elapsed = frame.now - self.active_since
        if settings.mode != "basic" and controls.role == self.rotation.previous_role:
            label = controls.role or "未识别角色，仅短按普攻"
            if controls.role and roles.tactics_for(controls) is None:
                label += "未适配，仅短按普攻"
            if label != self.last_role:
                self.last_role = label
                runner.log("战斗角色 · " + label)
        switch = (
            self.party.candidate(frame.image, hud.hp, elapsed, reactor=controls.reactor, pc=pc)
            if settings.mode == "party"
            else None
        )
        urgent = bool(switch and int(hud.hp.split("/")[0]) * 10 <= self.party.maximum * 3)
        move = self.rotation.choose(controls, elapsed, hud.seconds, switch, urgent, kills=hud.kills)
        if move == WAIT:
            self.next_frame = runner.clock() + 0.1
            return
        earliest = max(self.next_input, self.next_basic) if move == roles.BASIC else self.next_input
        if frame.now < earliest:
            # Refresh the decision. A pending basic attack may become a
            # charged sword or sweep before another normal tap is due.
            self.next_frame = min(earliest, runner.clock() + .1)
            return
        name, point = move.name, move.point or hud.attack
        runner.wait(0)
        frame_age = runner.clock() - frame.tick
        profiling.combat_input_gate(frame_age, backend=getattr(runner.vision, "backend", ""))
        if frame_age > 0.8 or runner.clock() - self.progress.start >= settings.seconds:
            self.interrupt()
            return

        duration = settings.burst_ms if move.hold else settings.hold_ms
        input_started = runner.clock()
        device = runner.device
        try:
            deadline = min(frame.tick + 0.8, self.progress.start + settings.seconds)
            with (device.combat_deadline(deadline, runner.clock)
                  if isinstance(device, ScreenDevice) else nullcontext()):
                if pc:
                    device.combat_action(move, duration)
                elif move.hold:
                    device.gesture(*point, *point, duration)
                else:
                    device.short_press(*point, settings.hold_ms)
        except StaleFrame:
            self.interrupt()
            return
        self.rotation.sent(move, controls, elapsed, hud.seconds)
        if name == "切换角色":
            self.party.sent(switch, elapsed)
            reason = "低生命" if urgent else ("反应釜高亮" if controls.reactor else "定时轮换")
            slot_index = {157: 1, 237: 2, 317: 3}.get(switch, 2)
            target = f"{switch} 号位" if pc else f"第 {slot_index} 名候补"
            runner.log(f"{reason} · 尝试切换到{target} · 当前生命 {hud.hp}")
        elif move.reason:
            detail = f" {duration} 毫秒" if move.hold else ""
            runner.log(f"{controls.role} · {move.reason} · 已发送{name}{detail}")
        self.counts[name] = self.counts.get(name, 0) + 1
        if pc and name == "普攻" and (self.counts[name] == 1 or self.counts[name] % 20 == 0):
            runner.log(f"本局已发送普攻 {self.counts[name]} 次 · 击败 {hud.kills}/{hud.total}")
        self._schedule(frame.tick, input_started, controls, name)

    def _schedule(self, tick, input_started, controls, name):
        # Leave time for the charged skill to resolve before a tap or swap.
        recovery = 0.7 if name == "技能长按" else 0.06
        interval = self.settings.interval_ms / 1000
        cinder_basic = self.progress.pc and controls.role == roles.CINDER and name == "普攻"
        if cinder_basic:
            self.next_basic = input_started + .65
        if cinder_basic or (self.progress.pc and not self.progress.weekly and self.rotation.feedback is not None):
            # Observe during the animation. Only the next tap needs to wait.
            self.next_input = input_started + interval
            interval = 0
        self.next_frame = max(tick + interval, self.runner.clock() + recovery)
