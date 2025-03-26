import matterlab_pumps.base_pump
import matterlab_valves.base_valve
from terminal import Terminal
class Junction:
    def __init__(self,
                 dev: matterlab_pumps.base_pump.SyringePump |  matterlab_valves.base_valve.SwitchingValve,
                 map: list["Junction" | Terminal]
                     ):
        self.dev = dev
        self.map = map
        isPump = isinstance(dev, matterlab_pumps.base_pump.SyringePump)
        if isPump:
            self.num_ports = dev.num_valve_port
        else:
            self.num_ports = dev.num_port
        if len(self.map) != self.num_ports:
            raise ValueError("The number of ports in the map does not match the number of ports in the device.")

    ## Mapping methods
    def add_nodes(self, count_nodes: int, junctions: list[tuple[int, "Junction"]] | None = None, terminals: list[tuple[int, Terminal]] | None = None) -> None:
        for i in range(count_nodes):
            self.map.append(Terminal())
        for terminal in terminals:
            self.map[terminal[0]] = terminal[1]
        for junction in junctions:
            self.map[junction[0]] = junction[1]
        
    ## Device control methods
    def open(self, port: int) -> None:
        self.dev.switch_port(port)   
    def open_path(self, path: list[int]) -> None:
        junc: list[Junction | Terminal] = self.map
        while True:
            junc.open(path[0])
            path = path[1:]
            if len(path) == 0:
                break
            junc = junc.map[path[0]]
