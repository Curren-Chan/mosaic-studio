"""GUIテストで共有する補助（偽の検出器・テスト画像）"""

from PySide6.QtGui import QImage, QColor


class FakeDetector:
    """NudeNet 形式の dict を返す偽の検出器"""

    def __init__(self, raw):
        self.raw = raw
        self.calls = 0

    def __call__(self, bgr):
        self.calls += 1
        return list(self.raw)


class RaisingDetector:
    def __init__(self, exc):
        self.exc = exc

    def __call__(self, bgr):
        raise self.exc


def _raw(label, score, box):
    return {"class": label, "score": score, "box": list(box)}


def _gradient_image(size=200):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    for y in range(size):
        for x in range(size):
            img.setPixelColor(x, y, QColor(x % 256, y % 256, (x + y) % 256, 255))
    return img
