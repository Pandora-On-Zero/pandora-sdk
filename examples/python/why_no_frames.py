"""Say why no hands arrive: the app's link to the gloves and each glove's state,
printed again whenever it changes."""
import pandora_glove

with pandora_glove.connect(name="why-no-frames") as gloves:
    shown = None
    status = gloves.status()
    while True:
        if status != shown:
            link = status.link
            print(f"link: {link.transport or 'none'}, {link.state}"
                  + (", firmware update running" if link.updating else ""))
            for glove in status.gloves:
                problems = [name for name in ("stalled", "needs_calibration",
                                              "firmware_mismatch", "hand_conflict")
                            if getattr(glove, name)]
                print(f"  {glove.device}: {', '.join(problems) or 'ok'}")
            shown = status
        if gloves.wait_ended(1.0):
            break
        status = gloves.latest_status() or status
