"""Small visual checks for passive polls. Never return a target for an action."""

from time import monotonic

from PIL import Image, ImageChops, ImageStat

from .viewport import BASE, upscaled_from


def native_frame(frame):
    return (
        isinstance(frame, Image.Image)
        and frame.size == BASE
        and frame.mode == "RGB"
        and not upscaled_from(frame)
    )


def _edge_score(vision, image, key):
    from .vision import icon_edges

    templates = getattr(vision, "templates", None)
    if not isinstance(templates, dict):
        return None
    box = templates.get(key)
    edge = getattr(vision, "edges", {}).get(key)
    if not box or len(box) != 6 or tuple(box[4:]) != BASE or edge is None:
        return None
    x, y, r, b = box[:4]
    if not (
        0 <= x < r <= BASE[0] and 0 <= y < b <= BASE[1] and min(r - x, b - y) >= 10
    ):
        return None
    crop = image.crop((x, y, r, b))
    if edge.size != 2 * crop.width * crop.height:
        return None
    return float(edge @ icon_edges(crop))


def world_controls_absent(vision, image):
    """Only for waiting out a victory animation. Any plausible icon ends the wait."""
    if not native_frame(image):
        return False
    for key in ("home_anchor", "bag", "menu"):
        score = _edge_score(vision, image, key)
        if score is None or not score < 0.25:
            return False
    return True


def menu_visible(vision, image):
    return native_frame(image) and all(
        (_edge_score(vision, image, key) or 0) >= 0.86 for key in ("mail", "events")
    )


def home_visible(vision, image):
    """Two distinct controls must have returned before requesting an early read."""
    return menu_visible(vision, image) or (
        native_frame(image)
        and all(
            (_edge_score(vision, image, key) or 0) >= 0.86
            for key in ("home_anchor", "menu")
        )
    )


def arrival_hint(vision, image, destination):
    """False can defer OCR. A possible arrival or missing calibration needs a full read."""
    if not native_frame(image):
        return None
    keys = {
        "estate": ("close",),
        "menu": ("mail", "events", "menu"),
        "warrant": ("warrant_book", "warrant_log"),
    }[destination]
    for key in keys:
        score = _edge_score(vision, image, key)
        if score is None:
            return None
        # Catch the first faint outline during a fade. The full read still
        # has to confirm all text, controls and any blocking dialogs.
        if not score < 0.45:
            return True
    return False


def wait_for_arrival(runner, destination, poll, deadline, *, early):
    """Only skip one regular poll or two half-interval polls before a full read."""
    interval = poll if early else poll / 2
    for _ in range(1 if early else 2):
        runner.wait(interval)
        image = runner.device.screenshot()
        if (
            runner.clock() >= deadline
            or not runner.fast_frames
            or arrival_hint(runner.vision, image, destination) is not False
        ):
            return image
    runner.wait(interval)
    return None


def regions_still(first, second, regions):
    if not native_frame(first) or not native_frame(second):
        return False
    for rect in regions:
        change = ImageChops.difference(first.crop(rect), second.crop(rect))
        if any(high > 2 for _, high in change.getextrema()):
            return False
    return True


def settled_list_frame(runner, still, timeout):
    """After a completed swipe, only return a current frame for full recognition."""
    if not runner.fast_frames:
        runner.wait(timeout)
        return None
    end = runner.clock() + timeout
    runner.wait(0.43)
    previous = runner.device.screenshot()
    for interval in (0.16, 0.20):
        if not native_frame(previous) or runner.clock() + interval >= end:
            break
        runner.wait(interval)
        current = runner.device.screenshot()
        if still(previous, current):
            return current
        previous = current
    # Charge the extra captures to the original wait budget on slower devices.
    runner.wait(max(0, end - runner.clock()))
    return None


class HomeMonitor:
    """Read-only status. Compare to the last full frame to catch gradual fades."""

    # Minimap badge, bag, menu, and the world interaction prompt.
    regions = (
        (252, 22, 294, 70),
        (1026, 32, 1072, 64),
        (1164, 28, 1215, 66),
        (692, 355, 823, 403),
    )

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.full_reads = 0
        self.reset()

    def reset(self):
        self.reference = ()
        self.remaining = 0
        self.state = None

    def read(self, vision, image):
        from .states import identify

        if self._unchanged(image):
            return self.state
        self.full_reads += 1
        view = vision.read(image)
        state = identify(view)
        if state.key == "home" and view.single("menu") and native_frame(image):
            self._remember(image)
            self.state = state
        return state

    def _remember(self, image):
        self.reference = tuple(image.crop(rect) for rect in self.regions)
        # MuMu frames carry the original BGR array in PIL metadata.
        for crop in self.reference:
            crop.info.clear()
        self.deadline = self.clock() + 7
        self.remaining = 2

    def _unchanged(self, image):
        if self.remaining and self.clock() < self.deadline and native_frame(image):
            for rect, ref in zip(self.regions, self.reference):
                diff = ImageChops.difference(ref, image.crop(rect))
                if max(ImageStat.Stat(diff).mean) > 5:
                    break
            else:
                self.remaining -= 1
                return True
        self.reset()
        return False
