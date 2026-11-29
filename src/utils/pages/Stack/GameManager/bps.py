from PySide6.QtWidgets import QWidget
from src.BMLCore import registrar
from src.utils.resources import ACT_PASTE

@registrar("core/gameManager.pages").add(
    "gameManager.bps", title="core.text.blueprint", icon=ACT_PASTE
)
class Bps(QWidget):
    def __init__(self, box):
        super().__init__(box.parent)
        self.init_wid()

    def init_wid(self):
        pass