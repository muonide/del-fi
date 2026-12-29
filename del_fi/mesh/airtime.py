"""How long a text message occupies the air, per hop."""

import math

OVERHEAD_BYTES = 33      # Meshtastic header, framing and encryption
LONG_FAST = (11, 250)    # spreading factor, bandwidth in kHz
MEDIUM_FAST = (9, 250)


def seconds(text_bytes: int, preset: tuple[int, int] = LONG_FAST) -> float:
    """Semtech's LoRa airtime formula at coding rate 4/5, 16-symbol preamble."""
    sf, bandwidth = preset
    payload = text_bytes + OVERHEAD_BYTES
    symbols = 8 + math.ceil((8 * payload - 4 * sf + 28 + 16) / (4 * sf)) * 5
    return (symbols + 16 + 4.25) * 2**sf / bandwidth / 1000
