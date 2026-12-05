"""Buzz the back of the hand once each time a glove starts gripping."""
import pandora_glove

BACK_OF_HAND = [0, 0, 0, 0, 0, 90]

with pandora_glove.connect(name="buzz-on-grip") as gloves:
    gloves.subscribe(rate_hz=60, bones=False)
    gripping = {}
    for hand in gloves.frames():
        if hand.grip and not gripping.get(hand.device):
            gloves.play_rtp(hand.device, BACK_OF_HAND, [120] * 6)
        gripping[hand.device] = hand.grip
