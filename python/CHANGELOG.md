# Changelog

What changed in each release of pandora-glove, newest first. Every change a
program may notice raises the version.

## 0.1.0 (unreleased)

- First release: the protocol's version 2 in pure Python, replacing
  `pandora-sdk` (0.6 and older). Frames, raw readings, debug values,
  devices, status, calibration bounds, tracker offsets and haptics through the
  running app; the hand placed on a tracker (`HandPlacer`, `bones_in_world`).
- Compared with `pandora-sdk`: no reading the receiver without the app
  (`open_receiver()`), no calibrating, no firmware updates and no Hall
  settings; those are the app's. `stop()` is `stop_haptics()`. New:
  `status()` and `latest_status()`.
