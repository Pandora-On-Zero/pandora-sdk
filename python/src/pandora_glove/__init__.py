"""Hands from the 01 Glove app, in pure Python.

    import pandora_glove

    with pandora_glove.connect() as gloves:
        gloves.subscribe(hands=["right"], rate_hz=50, bones=False)
        for hand in gloves.frames():
            print(hand.angles_deg)

The app must be running with its Protocol adapter on. What each message
holds is PROTOCOL.md, beside this package in the pandora-sdk repository.
"""
from pandora_glove.client import (
                                   CONNECTION_FAILED_CODES,
                                   DISCONNECTED_CODES,
                                   Client,
                                   ConnectionFailed,
                                   Disconnected,
                                   PandoraError,
                                   Server,
                                   ServerError,
                                   connect,
)
from pandora_glove.placement import (
                                   HandPlacer,
                                   Placement,
                                   PlacementState,
                                   bones_in_world,
                                   place_on_tracker,
                                   tracker_offset_pose,
)
from pandora_glove.protocol import (
                                   DEFAULT_PORT,
                                   PROTOCOL_VERSION,
                                   Calibration,
                                   Debug,
                                   Device,
                                   Frame,
                                   GloveStatus,
                                   LinkStatus,
                                   ProtocolError,
                                   Raw,
                                   Status,
                                   Subscription,
                                   TrackerMount,
)

__all__ = ["CONNECTION_FAILED_CODES", "DEFAULT_PORT", "DISCONNECTED_CODES", "PROTOCOL_VERSION",
           "Calibration", "Client", "ConnectionFailed", "Debug", "Device", "Disconnected",
           "Frame", "GloveStatus", "HandPlacer", "LinkStatus", "PandoraError", "Placement",
           "PlacementState", "ProtocolError", "Raw", "Server", "ServerError", "Status",
           "Subscription", "TrackerMount", "bones_in_world", "connect", "place_on_tracker",
           "tracker_offset_pose"]
