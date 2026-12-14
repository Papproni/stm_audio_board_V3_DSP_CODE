"""Pedal measurement session and offline SABQ PCM transport."""
import math
import struct
import threading
import wave

INFO, BEGIN, WRITE, RUN, STATUS, READ, CANCEL = range(0x30, 0x37)
UPLOAD_BYTES = 240
DOWNLOAD_BYTES = 504
SWEEP_SECONDS = 0.6
PRE_SECONDS = 0.1
FREQUENCIES = (30, 18000)


def knob_plan(axes):
    """Reflected mixed-radix traversal: one unlocked knob moves per step."""
    def walk(i, reverse):
        if i == len(axes):
            yield ()
            return
        axis = axes[i]
        indices = range(len(axis)-1, -1, -1) if reverse else range(len(axis))
        for j in indices:
            for tail in walk(i+1, reverse ^ bool(j & 1)):
                yield (axis[j],) + tail
    return walk(0, False)


def settings(mode, fixed, swept, grid):
    if mode not in ('all', 'one', 'fixed'):
        raise ValueError('Unknown profiling mode.')
    if mode == 'one' and not 0 <= swept < len(fixed):
        raise ValueError('Select the knob to sweep.')
    axes = tuple(grid if mode == 'all' or (mode == 'one' and i == swept) else (p,)
                 for i, p in enumerate(fixed))
    return knob_plan(axes)


def sweep(rate, block, dbfs, tail):
    if not -80 <= dbfs <= -6.1 or not 0.1 <= tail <= 1.25:
        raise ValueError('Use a level from −80 to −6.1 dBFS and a tail from 0.1 to 1.25 s.')
    pre, count, post = (round(s * rate) for s in (PRE_SECONDS, SWEEP_SECONDS, tail))
    total = pre + count + post
    data = bytearray((total + (-total % block)) * 3)
    start, stop = FREQUENCIES
    k = math.log(stop / start) / SWEEP_SECONDS
    peak = 8388607 * 10 ** (dbfs / 20)
    fade = round(0.01 * rate)
    for i in range(count):
        phase = math.tau * start * math.expm1(k * i / rate) / k
        ramp = min(1.0, i / fade, (count - 1 - i) / fade)
        q = round(peak * math.sin(phase) * (0.5 - 0.5 * math.cos(math.pi * ramp)))
        j = (pre + i) * 3
        data[j:j+3] = q.to_bytes(3, 'little', signed=True)
    return bytes(data)


def save_take(path, rate, stimulus, capture):
    if len(capture) != len(stimulus) or not capture or len(capture) % 3:
        raise ValueError('Incomplete PCM pair.')
    pair = bytearray(len(capture) * 2)
    for i in range(3):
        pair[i::6] = stimulus[i::3]
        pair[i+3::6] = capture[i::3]
    peak = max(abs(int.from_bytes(capture[i:i+3], 'little', signed=True))
               for i in range(0, len(capture), 3)) / 8388608
    tmp = path.with_suffix('.tmp')
    try:
        with wave.open(str(tmp), 'wb') as wav:
            wav.setparams((2, 3, rate, 0, 'NONE', 'not compressed'))
            wav.writeframes(pair)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return peak


class FastSerial:
    """Avoid waiting for a full 64-byte read when an ACK is only 16 bytes."""
    def __init__(self, serial_port):
        self.serial_port = serial_port

    def read(self, n):
        return self.serial_port.read(min(n, self.serial_port.in_waiting or 1))

    def write(self, data):
        return self.serial_port.write(data)


class Board:
    def __init__(self, device):
        self.request = device._request
        caps = self.request(INFO, b'')
        if len(caps) != 12:
            raise RuntimeError('Board firmware does not support pedal profiling. Update the DSP app.')
        self.rate, self.block, self.capacity = struct.unpack('<III', caps)
        if self.rate not in (48000, 96000) or not 1 <= self.block <= 1024 or self.capacity < self.block:
            raise RuntimeError('Unsupported profiler audio format.')

    def capture(self, pcm, stop: threading.Event):
        def check_cancel():
            if stop.is_set():
                raise InterruptedError('Measurement cancelled.')

        def ack(cmd, data=b''):
            if self.request(cmd, data) != b'\x00':
                raise RuntimeError('Missing firmware acknowledgement.')

        frames, remainder = divmod(len(pcm), 3)
        if remainder or not 0 < frames <= self.capacity or frames % self.block:
            raise ValueError('Stimulus does not fit the board capture buffer.')
        try:
            check_cancel()
            ack(BEGIN, struct.pack('<I', frames))
            for i in range(0, len(pcm), UPLOAD_BYTES):
                check_cancel()
                encoded = pcm[i:i+UPLOAD_BYTES].hex().upper().encode('ascii')
                ack(WRITE, struct.pack('<I', i) + encoded)
            check_cancel()
            ack(RUN)
            # Keep USB bulk traffic out of the timed interval unless cancelling.
            stop.wait(frames / self.rate + 0.08)
            for _ in range(12):
                check_cancel()
                status = self.request(STATUS, b'')
                if status == b'\x03':
                    break
                if status == b'\x04':
                    raise RuntimeError('Board missed an audio deadline or lost the codec clock; take rejected.')
                if status != b'\x02':
                    raise RuntimeError('Unexpected board capture state.')
                stop.wait(0.05)
            else:
                raise RuntimeError('Capture did not finish on the board.')
            result = bytearray()
            for i in range(0, len(pcm), DOWNLOAD_BYTES):
                check_cancel()
                packet = self.request(READ, struct.pack('<I', i))
                if len(packet) != min(DOWNLOAD_BYTES, len(pcm) - i):
                    raise RuntimeError('Incomplete capture response.')
                result.extend(packet)
            return bytes(result)
        finally:
            try:
                ack(CANCEL)
            except Exception:
                # USB may already be gone. The board independently bounds playback.
                pass