import matterlab_pumps.runze_pump
import themachine_pycontrol

# well documented parameters found in the RunzePump class definition
# these are just random values plugged in to play with it
pump = matterlab_pumps.runze_pump.RunzePump(
    com_port='/dev/ttyUSB0', 
    address=0,
    backlash_pos=80,
    # home_pos=40,
    syringe_volume=.0025,
    num_valve_port=12,
    baude
    )
pump.draw_and_dispense(volume=100,dispense_valve_port=7,draw_valve_port=6)
# pump.draw(1,1,2)
