"""Production SIP / Exotel / Plivo outbound telephony adapter interface.

Per challenge guidelines, outbound calling uses synthetic contacts and a browser WebRTC
simulator by default. This module defines the clean carrier interface for plugging in
India SIP trunking (Exotel / Tata / Airtel / Plivo) for consent-based pilots and 5L/day scale.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class OutboundDialRequest:
    retailer_id: str
    synthetic_contact_id: str
    preferred_language: str
    session_id: str
    consent_verified: bool = False


class TelephonyGatewayStub:
    """Consent-gated stub for production PSTN / SIP outbound dialers."""

    def initiate_outbound_call(self, req: OutboundDialRequest) -> dict[str, str]:
        if not req.consent_verified:
            return {
                "status": "SIMULATED_WEBRTC",
                "message": (
                    "Real PSTN calling disabled for synthetic contact "
                    f"'{req.synthetic_contact_id}'. Routing via browser WebRTC simulator."
                ),
                "session_id": req.session_id,
            }
        return {
            "status": "SIP_BRIDGE_READY",
            "message": "Configure EXOTEL_API_KEY / SIP_TRUNK_URI in .env to enable live PSTN audio.",
            "session_id": req.session_id,
        }
