"""Android page exits shared by the runner and the navigation graph."""

from . import warrant
from .flow_types import GUIDE_PAGES


def _mailbox_anchor(page):
    # Back has no screen coordinates. Several list labels may be visible at
    # once, so compare the topmost header independently of OCR output order.
    headers = page.find("mail") or page.find("mail_context")
    return min(headers, key=lambda hit: (hit.point[1], hit.point[0]), default=None)


def close_page(runner, screen) -> tuple[str, bool]:
    """Send one exit and return the page label and whether Android Back was used."""
    if screen.scene in warrant.PAGES:
        runner.press(screen, "warrant_close", "关闭侦探行令")
        return "行令", False

    if screen.scene == "mailbox":
        label = "邮箱"
        if not screen.find("close"):
            # Some mailbox layouts have no close template. Recheck the mailbox
            # through short gaps and prefer the icon if it has appeared.
            _, screen, _ = runner.confirm_control(
                screen, _mailbox_anchor, "页面已变化，未发送返回键", sliding=True
            )
            if not screen.find("close"):
                runner.device.back()
                runner.wait(0.8)
                return label, True
    else:
        label = "待办事项" if screen.scene in GUIDE_PAGES else "城中大事"

    runner.press(screen, "close", "关闭" + label)
    return label, False
