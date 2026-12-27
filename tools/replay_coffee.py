"""Replay Android peak orders from a video. All inputs are simulated locally.

Requires the `fast` extra in pyproject.toml. A recording does not react to clicks. A missed
checkmark can therefore indicate a timing mismatch or an actual recognition bug.
"""

import argparse
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class Recording:
    """Use video timestamps as the clock. Never start a device controller."""

    enhanced_capture = True

    def __init__(self, args):
        self.video = cv2.VideoCapture(str(args.video))
        if not self.video.isOpened():
            raise ValueError(f"无法读取录像 {args.video}")
        self.video.set(cv2.CAP_PROP_POS_MSEC, args.start * 1000)
        self.time = args.start
        self.skip = args.skip
        self.omitted = 0
        self.last_input = None
        self.foam_taps = 0

    def wait(self, seconds=0):
        self.time += seconds

    def clock(self):
        return self.time - self.omitted

    def screenshot(self, *, fast_android=False):
        from msa.viewport import Viewport

        # Approximate capture/input latency. Use the actual frame timestamp
        # after sampling, including for variable frame rate recordings.
        self.wait(.075)
        if self.skip and self.time >= self.skip[0]:
            print(f"跳过录像停顿 {self.skip[0]:.2f}–{self.skip[1]:.2f} 秒")
            self.omitted = max(0, self.skip[1] - self.time)
            self.time += self.omitted
            self.skip = None
        while self.video.grab():
            stamp = self.video.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if stamp + .001 < self.time:
                continue
            ok, frame = self.video.retrieve()
            if not ok:
                break
            self.time = stamp
            image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            view = Viewport.detect(image)
            if view is None:
                raise ValueError("请使用仅包含横屏游戏画面的录像")
            return view.image(image, fast_resize=fast_android and image.size == (1920, 1080))
        raise EOFError("录像结束")

    def tap(self, x, y):
        self.last_input = (round(self.time, 2), x, y)
        if (x, y) == (1083, 585):
            self.foam_taps += 1
        self.wait(.115)

    def gesture(self, x, y, end_x, end_y, duration):
        self.last_input = (round(self.time, 2), x, y, end_x, end_y, duration)
        self.wait(duration / 1000)


def verify_receipt(runner, folder):
    from msa import coffee
    from msa.ledger import Ledger

    runner.until({"coffee_score"}, 30, "未找到成绩页")
    (score, count), point = coffee.stable_peak_summary(runner)
    runner.device.tap(*point)
    frame = runner.until({"coffee_result"}, 15, "未找到结算页")
    options = {"stage": "peak", "autoPeak": True, "claimReward": True, "reserve": 0}
    stage, _ = coffee.config(options)
    result, _ = coffee.settlement(frame, stage.reward, claim=True, score=score, auto_peak=True)
    completed = f"完成 {count} 单" if count is not None else "单数未确认"
    print(f"结算 {score} PT，{completed}，行程 {result['have']}，标价 {result['rewardCost']}")

    # Clips can start mid-round. Seed an isolated ledger with the pre-claim
    # balance, then run the actual receipt and post-claim balance checks.
    book = Ledger("offline", lambda *a, **kw: None, folder)
    before = {"item": stage.name, "cost": stage.reward, "have": result["have"], "goal": 0}
    row = book.preview("coffee", {"tab": "day", "name": stage.name}, before, "offline", options)
    coffee.claim_reward(runner, book, book.save(row, "pending", "offline", score=score))
    print("模拟领奖核验", book.latest("coffee")["message"])


def run(args, folder):
    from msa import orders
    from msa.flow import Manual, Runner
    from msa.vision import Vision

    device = Recording(args)
    completed = 0

    def submitted(count, description, sales):
        nonlocal completed
        completed = count
        print(f"{device.time:.2f}s  {count:02d}  {description}  {sales if sales is not None else '待结算'}")

    try:
        runner = Runner(device, Vision(provider="fast"), lambda *a, **kw: None,
                        wait=device.wait, clock=device.clock, serial="offline")
        runner.task = "activity"
        while True:
            image = device.screenshot()
            if orders.panel(image) == "coffee_beans" and not orders.ready(image) and orders.ticket(image):
                break
        served = orders.serve(runner, submitted, goal=0, current=args.sales, heat=True, seconds=args.seconds)
        if not served or served != completed:
            raise Manual(f"未核对到完整提交记录，模拟提交 {served} 单，记录 {completed} 单")
        if args.expect is not None and completed != args.expect:
            raise Manual(f"预计模拟提交 {args.expect} 单，实际 {completed} 单")
        if args.receipt:
            verify_receipt(runner, folder)
        return 0
    except (Manual, EOFError) as exc:
        print(f"{device.time:.2f}s  {exc}，最后模拟输入 {device.last_input}")
        return 1
    finally:
        device.video.release()
        print(f"模拟提交 {completed} 单，打发点击 {device.foam_taps} 次")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--start", type=float, default=0, help="起始时间（秒）")
    parser.add_argument("--sales", type=int, default=0, help="片段起始营收")
    parser.add_argument("--seconds", type=int, default=45, help="片段起始倒计时")
    parser.add_argument("--expect", type=int, help="校验片段内的模拟提交单数")
    parser.add_argument("--skip", type=float, nargs=2, metavar=("FROM", "TO"), help="跳过原片停顿（秒）")
    parser.add_argument("--receipt", action="store_true", help="继续核验成绩、领取回执和剩余行程")
    args = parser.parse_args()
    if args.skip and not args.start <= args.skip[0] < args.skip[1]:
        parser.error("跳过区间必须在起始时间之后且按顺序排列")
    cv2.setNumThreads(2)
    with TemporaryDirectory(prefix="msa-coffee-") as temp:
        os.environ["MSA_DATA"] = temp
        return run(args, Path(temp))


if __name__ == "__main__":
    raise SystemExit(main())
