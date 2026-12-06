from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from microbr_decode import _decode
from microbr_decode.br_format import (
    decode_song_directory,
    inspect_path,
    parse_song_format,
    parse_take_events,
)
from microbr_decode.rdac_brwc import BRWCRdacDecoder


def _write_take_evt(
    directory: Path,
    events: list[tuple[int, int, int, int, int, int, int]],
    *,
    page_size: int = 16384,
    num_ev: int = 64,
) -> None:
    """Create a minimal TAKE_EVT.BR0 with (track0, vtrack0, flags, start_page, data_off, tstart, blen)."""
    tracks = 8
    vtracks = 8
    header = bytearray(0x60 + tracks * vtracks * 8 + num_ev * 0x20)
    header[:16] = b"BOSS BR0 Format "
    header[16:32] = b"TAKE_EVT Ver0.00"
    header[32:48] = b"BR-900          "
    struct.pack_into("<BBHIII", header, 0x30, tracks, vtracks, num_ev, page_size, 0x260, 0)

    # Initialize list heads to empty (0xffff, 0xffff, 0)
    for i in range(tracks * vtracks):
        struct.pack_into("<HHHH", header, 0x60 + i * 8, 0xFFFF, 0xFFFF, 0, 0)

    by_tv: dict[tuple[int, int], list[int]] = {}
    for ev_idx, (t, v, flags, page, data_off, tstart, blen) in enumerate(events):
        by_tv.setdefault((t, v), []).append(ev_idx)
        eoff = 0x60 + tracks * vtracks * 8 + ev_idx * 0x20
        struct.pack_into(
            "<BBBBHHHHIIIII",
            header,
            eoff,
            t,
            v,
            flags,
            2,
            1,
            0xFFFF,
            0xFFFF,
            0,
            page,
            data_off,
            tstart,
            blen,
            0,
        )

    for (t, v), idxs in by_tv.items():
        slot = 0x60 + (t * vtracks + v) * 8
        struct.pack_into("<HHHH", header, slot, idxs[0], idxs[-1], len(idxs), 0)
        for pos, ev_idx in enumerate(idxs):
            eoff = 0x60 + tracks * vtracks * 8 + ev_idx * 0x20
            prev_idx = idxs[pos - 1] if pos > 0 else 0xFFFF
            next_idx = idxs[pos + 1] if pos + 1 < len(idxs) else 0xFFFF
            struct.pack_into("<HH", header, eoff + 6, prev_idx, next_idx)

    (directory / "TAKE_EVT.BR0").write_bytes(bytes(header))


def _write_song(
    directory: Path,
    *,
    valid_info: bool = True,
    mode_code: int = 2,
    sr_code: int = 1,
    take_dat: bytes | None = None,
    events: list[tuple[int, int, int, int, int, int, int]] | None = None,
) -> None:
    directory.mkdir(parents=True)
    header = bytearray(500)
    header[:16] = b"BOSS BR0 Format "
    header[16:32] = b"SONGINFO2Ver1.00"
    header[32:48] = b"BR-900          "
    header[48:64] = b"SONG0000        "
    header[0x60] = sr_code
    header[0x61] = mode_code
    if not valid_info:
        header[:16] = b"not a BR header "
    (directory / "SONGINF2.BR0").write_bytes(header)

    bs0_header = bytearray(b"BOSS BS0 BFORMAT" + bytes(48))
    bs0_header[0x34:0x37] = b"MBR"
    for name in ("SONGPRM.BR1", "ARRANGE3.BR1", "EFFECTS3.BR1"):
        (directory / name).write_bytes(bytes(bs0_header))

    if events is not None:
        _write_take_evt(directory, events)
    if take_dat is not None:
        (directory / "TAKE_DAT.BR0").write_bytes(take_dat)
    else:
        (directory / "TAKE_DAT.BR0").write_bytes(bytes(range(16)))


class InspectPathTests(unittest.TestCase):
    def test_reads_song_identity_and_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            card = Path(temp_dir) / "card"
            song_dir = card / "SONG0000.BR0"
            _write_song(song_dir)

            root, songs = inspect_path(card)

            self.assertEqual(root, card)
            self.assertEqual(len(songs), 1)
            self.assertEqual(songs[0].song_name, "SONG0000")
            self.assertEqual(songs[0].recorder_model, "BR-900")
            self.assertEqual(songs[0].files["TAKE_DAT.BR0"], 16)
            self.assertEqual(songs[0].files["TAKE_DT1.BR0"], None)
            self.assertFalse(songs[0].invalid_headers)

    def test_accepts_project_root_containing_br0_folder(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            _write_song(project / "BR0" / "SONG0000.BR0")

            root, songs = inspect_path(project)

            self.assertEqual(root, project / "BR0")
            self.assertEqual(len(songs), 1)

    def test_detects_invalid_song_header(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            song_dir = Path(temp_dir) / "SONG0000.BR0"
            _write_song(song_dir, valid_info=False)

            _, songs = inspect_path(song_dir)

            self.assertIn("SONGINF2.BR0", songs[0].invalid_headers)
            self.assertIsNone(songs[0].song_name)


class BRWCDecoderTests(unittest.TestCase):
    def test_parses_format_and_events(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            song_dir = Path(temp_dir) / "SONG0000.BR0"
            _write_song(
                song_dir,
                mode_code=2,
                sr_code=1,
                take_dat=bytes(16384 * 2),
                events=[
                    (0, 0, 0x40, 1, 0, 10, 5),
                    (3, 0, 0x40, 0, 0, 0, 20),
                    (3, 0, 0x60, 0, 0, 20, 5),  # muted (0x20 bit set)
                ],
            )
            fmt = parse_song_format(song_dir)
            self.assertIsNotNone(fmt)
            assert fmt is not None
            self.assertEqual(fmt.sample_rate, 44100)
            self.assertEqual(fmt.mode_words, 6)
            self.assertEqual(fmt.block_bytes, 12)
            self.assertEqual(fmt.page_size, 16384)
            self.assertEqual(fmt.blocks_per_page, 1364)
            self.assertEqual(fmt.hardware_id, "MBR")

            evs = parse_take_events(song_dir)
            self.assertEqual(len(evs), 2)
            self.assertEqual([(e.track, e.start_page, e.block_count) for e in evs], [(1, 1, 5), (4, 0, 20)])

    def test_decodes_all_dispatch_patterns_without_error(self) -> None:
        for mw in (4, 5, 6, 7, 8):
            dec = BRWCRdacDecoder(mw)
            blk = bytearray(mw * 2)
            for pat in range(256):
                blk[0] = pat & 0xF0
                blk[2] = (pat & 0x0F) << 4
                samples = dec.decode_block(blk)
                self.assertEqual(len(samples), 16)
                for s in samples:
                    self.assertGreaterEqual(s, -32768)
                    self.assertLessEqual(s, 32767)

    def test_decodes_uncompressed_pcm16_mode(self) -> None:
        dec = BRWCRdacDecoder(16)
        raw = struct.pack("<16h", *range(-8, 8))
        self.assertEqual(dec.decode_block(raw), list(range(-8, 8)))

    def test_decode_command_writes_wav_and_mixdown(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            song_dir = Path(temp_dir) / "SONG0000.BR0"
            out_dir = Path(temp_dir) / "out"
            # Two pages of 16KB with PCM16 mode (mode_code=0 -> 32B/block, 512 blocks/page)
            dat = bytearray(16384 * 2)
            # Track 1 at page 0: 20 blocks of constant 1000
            for b in range(20):
                struct.pack_into("<16h", dat, b * 32, *([1000] * 16))
            # Track 2 at page 1: 20 blocks of constant 2000
            for b in range(20):
                struct.pack_into("<16h", dat, 16384 + b * 32, *([2000] * 16))

            _write_song(
                song_dir,
                mode_code=0,
                sr_code=1,
                take_dat=bytes(dat),
                events=[
                    (0, 0, 0x40, 0, 0, 0, 20),
                    (1, 0, 0x40, 1, 0, 0, 20),
                ],
            )
            decoded = decode_song_directory(song_dir)
            self.assertEqual(len(decoded.tracks), 2)
            self.assertEqual(len(decoded.mixdown), 20 * 16)

            stdout = StringIO()
            stderr = StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = _decode(song_dir, out_dir, split_tracks=True)

            self.assertEqual(rc, 0)
            mix_wav = out_dir / "SONG0000.wav"
            t1_wav = out_dir / "SONG0000_T1_V1.wav"
            t2_wav = out_dir / "SONG0000_T2_V1.wav"
            self.assertTrue(mix_wav.is_file())
            self.assertTrue(t1_wav.is_file())
            self.assertTrue(t2_wav.is_file())
            with wave.open(str(mix_wav), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                self.assertEqual(wf.getframerate(), 44100)
                self.assertEqual(wf.getnframes(), 20 * 16)

    def test_decode_command_errors_when_no_events(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            song_dir = Path(temp_dir) / "SONG0000.BR0"
            out_dir = Path(temp_dir) / "out"
            _write_song(song_dir)
            stdout = StringIO()
            stderr = StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = _decode(song_dir, out_dir)

            self.assertEqual(rc, 2)
            self.assertFalse((out_dir / "SONG0000.wav").exists())


if __name__ == "__main__":
    unittest.main()
