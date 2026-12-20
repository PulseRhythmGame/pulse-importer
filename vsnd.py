"""Звук Source 2, стерео PCM16 с несжатым потоком после блока CTRL."""

import struct
import wave

RATE = 44100


def sound_header(frames):
    if not 0 < frames <= 0x7FFFFFFF // 4:
        raise ValueError("Недопустимая длина звука.")
    fields = (
        b"_class\0CVoiceContainerDefault\0m_bRegisteredVMix\0m_nResourceName\0m_vSound\0"
        b"m_Sentences\0m_nRate\0m_nFormat\0PCM16\0m_nChannels\0m_nLoopStart\0m_nSampleCount\0"
        b"m_flDuration\0m_nStreamingSize\0m_nLoopEnd\0m_pEnvelopeAnalyzer\0"
    )
    strings = fields + b"\0\0" + struct.pack("<I", 16)
    # Два объекта KV3, затем значения, типы полей и маркер конца.
    container = (5, 9, 0, 1, 2, 3, -1, 4)
    sound = (5, 0, 6, RATE, 7, 8, 9, 2, 10, -1, 11, frames, 12, 13, frames * 4, 14, 15, 0)
    values = struct.pack("<26id", *container, *sound, frames / RATE)
    types = bytes([9, 6, 14, 6, 9, 8, 11, 6, 12, 11, 12, 5, 12, 15, 1])
    properties = values + types + b"\x00\xdd\xee\xff"
    # Оба блока короткие, для LZ4 достаточно одного литерала на блок.
    a = bytes([240, len(strings) - 15]) + strings
    b = bytes([240, len(properties) - 15]) + properties
    kv3 = b"\x053VK" + bytes.fromhex("7c161274e9069846aff2e63eb59037e7")
    layout = (1, 0x40000000, len(fields), 1, 0, len(types), 0x10002)
    sizes = (len(strings) + len(properties), len(a) + len(b), 0, 0, 0, 0)
    buffers = (len(strings), len(a), len(properties), len(b), 0, 0, 23, 1, 15, 2, 1, 1)
    kv3 += struct.pack("<25I", *layout, *sizes, *buffers) + a + b
    return (
        struct.pack("<IHHII4sII4sII8x", 48 + len(kv3), 12, 5, 8, 2, b"DATA", 28, 0, b"CTRL", 16, len(kv3))
        + kv3
    )


def write_sound(source, target, start_ms=0):
    with wave.open(str(source), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 2, 2):
            raise ValueError("Нужен звук 44100 Гц, стерео, 16 бит.")
        start = round(start_ms * RATE / 1000)
        frames = wav.getnframes() - start
        header = sound_header(frames)
        wav.setpos(start)
        with target.open("xb") as output:
            output.write(header)
            while chunk := wav.readframes(65536):
                output.write(chunk)
            if output.tell() != len(header) + frames * 4:
                raise ValueError("Неполная запись звука.")
