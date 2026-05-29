import serial
import time
for i in range(5):
    t = time.time()
    s = serial.Serial('/dev/ttyUSB0', 9600, timeout=0.2)
    s.close()
    print(f'open/close {i}: {time.time()-t:.3f}s')

