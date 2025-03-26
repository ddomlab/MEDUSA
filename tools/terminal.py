import matterlab_pumps.base_pump
import matterlab_valves.base_valve
from junction import Junction
class Terminal:
    def __init__(self,
                 name: str | None = None,
                 device: any | None = None):
        self.name = name
        self.device = device # possible hotplate control class or something later
    def pull(self,, pull_from: Junction | "Terminal") -> None:
        