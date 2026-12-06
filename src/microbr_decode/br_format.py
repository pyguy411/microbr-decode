from __future__ import annotations

from array import array
from dataclasses import dataclass
from pathlib import Path
import struct
import wave

from microbr_decode.rdac_brwc import BRWCRdacDecoder

SONG_FILE_NAMES = (
    "SONGINF2.BR0",
    "SONGPRM.BR1",
    "ARRANGE3.BR1",
    "EFFECTS3.BR1",
    "TAKE_DAT.BR0",
    "TAKE_DT1.BR0",
    "TAKE_DT2.BR0",
    "TAKE_EVT.BR0",
)

BR0_SIGNATURE = b"BOSS BR0 Format "
BS0_SIGNATURE = b"BOSS BS0 BFORMAT"

SAMPLE_RATES = {
    0: 48000,
    1: 44100,
    2: 32000,
}

MODE_WORDS_MAP = {
    0: 16,  # Uncompressed 16-bit PCM (32 bytes / 16 samples)
    1: 8,   # RDAC 16 bytes / 16 samples
    2: 6,   # RDAC 12 bytes / 16 samples (Micro-BR Hi-Fi / MT2)
    3: 5,   # RDAC 10 bytes / 16 samples
    4: 4,   # RDAC 8 bytes / 16 samples
}

MODE_LABELS = {
    16: "PCM16 (32B/block)",
    8: "RDAC-8W (16B/block)",
    6: "RDAC-6W / MT2 (12B/block)",
    5: "RDAC-5W (10B/block)",
    4: "RDAC-4W (8B/block)",
}


@dataclass(frozen=True)
class SongAudioFormat:
    sample_rate: int
    mode_words: int
    mode_label: str
    block_bytes: int
    tracks: int
    vtracks: int
    page_size: int
    data_bytes_per_page: int
    blocks_per_page: int
    hardware_id: str | None


@dataclass(frozen=True)
class TakeEvent:
    index: int
    track: int
    vtrack: int
    take_id: int
    flags: int
    muted: bool
    start_page: int
    data_offset_blocks: int
    timeline_start_block: int
    block_count: int


@dataclass(frozen=True)
class SongInspection:
    directory: Path
    song_name: str | None
    recorder_model: str | None
    files: dict[str, int | None]
    invalid_headers: tuple[str, ...]
    audio_format: SongAudioFormat | None = None
    active_events: tuple[TakeEvent, ...] = ()


@dataclass(frozen=True)
class DecodedTrack:
    track: int
    vtrack: int
    samples: array


@dataclass(frozen=True)
class DecodedSong:
    directory: Path
    song_name: str
    audio_format: SongAudioFormat
    tracks: tuple[DecodedTrack, ...]
    mixdown: array


def _read_fixed_text(data: bytes, start: int, length: int) -> str | None:
    if len(data) < start + length:
        return None
    text = data[start : start + length].decode("ascii", errors="replace")
    text = text.replace("\x00", "").strip()
    return text or None


def _song_directory(path: Path) -> Path:
    if not path.is_dir():
        raise ValueError(f"Not a directory: {path}")

    if path.name.upper().startswith("SONG") and path.name.upper().endswith(".BR0"):
        return path

    candidate = path / "BR0"
    if candidate.is_dir():
        path = candidate
    if not list(path.glob("SONG*.BR0")):
        raise ValueError(f"No SONG*.BR0 directories found in {path}")
    return path


def _data_bytes_per_page(mode_words: int, page_size: int) -> int:
    """Compute usable RDAC bytes per page (FUN_0041ce80)."""
    if mode_words == 4:
        return page_size & 0xFFF0
    if mode_words == 5:
        return ((page_size >> 1) // 10) * 0x14 & 0xFFFF
    if mode_words == 6:
        return ((page_size >> 1) // 0xC) * 0x18 & 0xFFFF
    if mode_words == 8:
        return page_size & 0xFFE0
    if mode_words == 16:
        return page_size & 0xFFC0
    return 0x4000


def parse_song_format(directory: Path) -> SongAudioFormat | None:
    """Parse sample rate, RDAC mode, page geometry, and hardware ID from BR files."""
    info_path = directory / "SONGINF2.BR0"
    evt_path = directory / "TAKE_EVT.BR0"
    if not info_path.is_file() or not evt_path.is_file():
        return None

    info = info_path.read_bytes()
    evt = evt_path.read_bytes()
    if not info.startswith(BR0_SIGNATURE) or len(info) < 0x62:
        return None
    if not evt.startswith(BR0_SIGNATURE) or len(evt) < 0x40:
        return None

    model = _read_fixed_text(info, 32, 16)
    if model == "BR-532":
        sr_code = info[0x50]
        mode_code = info[0x51]
    else:
        sr_code = info[0x60]
        mode_code = info[0x61]

    sample_rate = SAMPLE_RATES.get(sr_code)
    mode_words = MODE_WORDS_MAP.get(mode_code)
    if sample_rate is None or mode_words is None:
        return None

    tracks, vtracks, _num_ev, page_size, _unk1, _unk2 = struct.unpack_from("<BBHIII", evt, 0x30)
    if page_size == 0 or tracks == 0 or vtracks == 0:
        return None

    block_bytes = mode_words * 2
    data_bytes = _data_bytes_per_page(mode_words, page_size)
    blocks_per_page = data_bytes // block_bytes if block_bytes else 0

    hardware_id: str | None = None
    prm_path = directory / "SONGPRM.BR1"
    if prm_path.is_file():
        prm = prm_path.read_bytes()
        if prm.startswith(BS0_SIGNATURE) and len(prm) >= 0x40:
            hardware_id = _read_fixed_text(prm, 0x34, 12)

    return SongAudioFormat(
        sample_rate=sample_rate,
        mode_words=mode_words,
        mode_label=MODE_LABELS.get(mode_words, f"RDAC-{mode_words}W"),
        block_bytes=block_bytes,
        tracks=tracks,
        vtracks=vtracks,
        page_size=page_size,
        data_bytes_per_page=data_bytes,
        blocks_per_page=blocks_per_page,
        hardware_id=hardware_id,
    )


def parse_take_events(directory: Path) -> list[TakeEvent]:
    """Parse active (unmuted) take events from TAKE_EVT.BR0."""
    evt_path = directory / "TAKE_EVT.BR0"
    if not evt_path.is_file():
        return []
    evt = evt_path.read_bytes()
    if not evt.startswith(BR0_SIGNATURE) or len(evt) < 0x60:
        return []

    tracks, vtracks, num_ev, _page_sz, _unk1, _unk2 = struct.unpack_from("<BBHIII", evt, 0x30)
    list_table_end = 0x60 + tracks * vtracks * 8
    if len(evt) < list_table_end + num_ev * 0x20:
        return []

    events: list[TakeEvent] = []
    off = 0x60
    for track_idx in range(tracks):
        for vtrack_idx in range(vtracks):
            head, _tail, cnt, _pad = struct.unpack_from("<HHHH", evt, off)
            off += 8
            if cnt == 0:
                continue
            idx = head
            seen = 0
            while idx != 0xFFFF and seen < cnt and idx < num_ev:
                eoff = list_table_end + idx * 0x20
                (
                    _b0,
                    _b1,
                    flags,
                    _b3,
                    take_id,
                    _prev,
                    nxt,
                    _u_a,
                    page_u32,
                    data_off,
                    tstart,
                    blen,
                    _u1c,
                ) = struct.unpack_from("<BBBBHHHHIIIII", evt, eoff)
                muted = bool(flags & 0x20)
                if not muted and blen > 0:
                    events.append(
                        TakeEvent(
                            index=idx,
                            track=track_idx + 1,
                            vtrack=vtrack_idx + 1,
                            take_id=take_id,
                            flags=flags,
                            muted=muted,
                            start_page=page_u32 & 0xFFFF,
                            data_offset_blocks=data_off,
                            timeline_start_block=tstart,
                            block_count=blen,
                        )
                    )
                idx = nxt
                seen += 1
    return events


def inspect_song_directory(directory: Path) -> SongInspection:
    info_path = directory / "SONGINF2.BR0"
    info = info_path.read_bytes() if info_path.is_file() else b""

    invalid_headers: list[str] = []
    if info and not info.startswith(BR0_SIGNATURE):
        invalid_headers.append("SONGINF2.BR0")

    model = _read_fixed_text(info, 32, 16) if info.startswith(BR0_SIGNATURE) else None
    song_name = _read_fixed_text(info, 48, 16) if info.startswith(BR0_SIGNATURE) else None

    for name in ("SONGPRM.BR1", "ARRANGE3.BR1", "EFFECTS3.BR1"):
        file_path = directory / name
        if file_path.is_file() and not file_path.read_bytes().startswith(BS0_SIGNATURE):
            invalid_headers.append(name)

    files = {
        name: (directory / name).stat().st_size if (directory / name).is_file() else None
        for name in SONG_FILE_NAMES
    }

    audio_format = parse_song_format(directory)
    active_events = tuple(parse_take_events(directory))

    return SongInspection(
        directory=directory,
        song_name=song_name,
        recorder_model=model,
        files=files,
        invalid_headers=tuple(invalid_headers),
        audio_format=audio_format,
        active_events=active_events,
    )


def inspect_path(path: Path) -> tuple[Path, list[SongInspection]]:
    root = _song_directory(path)
    if root.name.upper().startswith("SONG") and root.name.upper().endswith(".BR0"):
        directories = [root]
        card_root = root.parent
    else:
        directories = sorted(root.glob("SONG*.BR0"))
        card_root = root

    return card_root, [inspect_song_directory(directory) for directory in directories]


def _c_trunc_div(num: int, den: int) -> int:
    if num >= 0:
        return num // den
    return -((-num) // den)


def decode_track_events(
    dat: bytes | memoryview,
    events: list[TakeEvent],
    audio_format: SongAudioFormat,
    total_blocks: int,
) -> array:
    """Decode one track/vtrack event chain into a mono 16-bit PCM array."""
    samples = array("h", [0]) * (total_blocks * 16)
    decoder = BRWCRdacDecoder(audio_format.mode_words)

    page_size = audio_format.page_size
    block_bytes = audio_format.block_bytes
    blocks_per_page = audio_format.blocks_per_page
    fade_blocks = int(audio_format.sample_rate * 0.005792 * 0.0625)
    fade_samples = fade_blocks * 16
    dat_mv = memoryview(dat)

    prev_end = -1
    for ev in sorted(events, key=lambda e: e.timeline_start_block):
        if ev.timeline_start_block >= total_blocks:
            continue
        if ev.timeline_start_block != prev_end:
            decoder.reset()

        block_limit = min(ev.block_count, total_blocks - ev.timeline_start_block)
        for rel in range(block_limit):
            abs_blk = ev.data_offset_blocks + rel
            page = ev.start_page + (abs_blk // blocks_per_page)
            blk_in_page = abs_blk % blocks_per_page
            byte_off = page * page_size + blk_in_page * block_bytes
            if byte_off + block_bytes > len(dat_mv):
                raise ValueError(
                    f"Event {ev.index} out of bounds in TAKE_DAT.BR0 "
                    f"(offset {byte_off + block_bytes} > {len(dat_mv)})"
                )

            pcm16 = decoder.decode_block(dat_mv[byte_off : byte_off + block_bytes])

            if fade_blocks > 0:
                if rel < fade_blocks:
                    base = rel * 16
                    pcm16 = [
                        _c_trunc_div(pcm16[j] * (base + j), fade_samples) for j in range(16)
                    ]
                elif rel >= ev.block_count - fade_blocks:
                    rem = (ev.block_count - rel) * 16
                    pcm16 = [
                        _c_trunc_div(pcm16[j] * (rem - j), fade_samples) for j in range(16)
                    ]

            out_off = (ev.timeline_start_block + rel) * 16
            samples[out_off : out_off + 16] = array("h", pcm16)

        prev_end = ev.timeline_start_block + ev.block_count

    return samples


def mix_tracks(tracks: list[DecodedTrack], total_samples: int) -> array:
    """Sum mono tracks into a clipped 16-bit PCM mixdown."""
    if len(tracks) == 1:
        return tracks[0].samples

    mix = array("h", [0]) * total_samples
    pcm_lists = [t.samples for t in tracks]
    for i in range(total_samples):
        val = 0
        for pcm in pcm_lists:
            val += pcm[i]
        if val > 32767:
            val = 32767
        elif val < -32768:
            val = -32768
        mix[i] = val
    return mix


def decode_song_directory(directory: Path) -> DecodedSong:
    """Decode all active tracks of a SONG*.BR0 directory."""
    inspection = inspect_song_directory(directory)
    if inspection.audio_format is None:
        raise ValueError(f"Missing or invalid SONGINF2.BR0 / TAKE_EVT.BR0 in {directory}")

    dat_path = directory / "TAKE_DAT.BR0"
    if not dat_path.is_file() or dat_path.stat().st_size == 0:
        raise ValueError(f"Empty or missing TAKE_DAT.BR0 in {directory}")

    if not inspection.active_events:
        raise ValueError(f"No active (unmuted) take events found in {directory}")

    dat = dat_path.read_bytes()
    by_track: dict[tuple[int, int], list[TakeEvent]] = {}
    max_block = 0
    for ev in inspection.active_events:
        by_track.setdefault((ev.track, ev.vtrack), []).append(ev)
        end = ev.timeline_start_block + ev.block_count
        if end > max_block:
            max_block = end

    decoded_tracks: list[DecodedTrack] = []
    for (track_num, vtrack_num), evs in sorted(by_track.items()):
        pcm = decode_track_events(dat, evs, inspection.audio_format, max_block)
        decoded_tracks.append(DecodedTrack(track=track_num, vtrack=vtrack_num, samples=pcm))

    mixdown = mix_tracks(decoded_tracks, max_block * 16)
    song_name = inspection.song_name or directory.stem
    return DecodedSong(
        directory=directory,
        song_name=song_name,
        audio_format=inspection.audio_format,
        tracks=tuple(decoded_tracks),
        mixdown=mixdown,
    )


def write_wav_mono_16(path: Path, samples: array, sample_rate: int) -> None:
    """Write signed 16-bit mono PCM samples to a WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(samples.tobytes())
