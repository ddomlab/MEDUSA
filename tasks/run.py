import matterlab_pumps.runze_pump

# well documented parameters found in the RunzePump class definition
# these are just random values plugged in to play with it
pump = matterlab_pumps.runze_pump.TecanXCPump(
    com_port='/dev/ttyUSB0', 
    address=1,
    syringe_volume=.005,
    num_valve_port=2,
    )
pump.connect()
pump.draw_and_dispense(1,1,2)
pump.disconnect() 