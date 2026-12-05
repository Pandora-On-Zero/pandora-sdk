"""Print the right hand's index finger joint angles, 20 times a second."""
import pandora_glove

with pandora_glove.connect(name="print-hands") as gloves:
    gloves.subscribe(hands=["right"], rate_hz=20, bones=False)
    for hand in gloves.frames():
        mcp, pip, dip, abduction = hand.angles_deg[1]
        print(f"{hand.device}  MCP {mcp:5.1f}  PIP {pip:5.1f}  DIP {dip:5.1f}  "
              f"abduction {abduction:+5.1f}")
