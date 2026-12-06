import argparse
import sys
from pathlib import Path

from microbr_decode.br_format import (
    decode_song_directory,
    inspect_path,
    write_wav_mono_16,
)


def _inspect(path: Path) -> int:
    try:
        card_root, songs = inspect_path(path)
    except (OSError, ValueError) as error:
        print(f"microbr-decode: {error}", file=sys.stderr)
        return 2

    print(f"Card directory: {card_root}")
    print(f"Songs found: {len(songs)}")
    for song in songs:
        print(f"\n{song.directory.name}")
        print(f"  Song name: {song.song_name or 'unknown'}")
        print(f"  Recorder identifier: {song.recorder_model or 'unknown'}")
        if song.audio_format and song.audio_format.hardware_id:
            print(f"  Hardware ID: {song.audio_format.hardware_id}")
        if song.invalid_headers:
            print(f"  Invalid metadata headers: {', '.join(song.invalid_headers)}")
        for name, size in song.files.items():
            description = "missing" if size is None else f"{size} bytes"
            print(f"  {name}: {description}")

        if song.audio_format:
            fmt = song.audio_format
            print(
                f"  Audio format: {fmt.mode_label}, {fmt.sample_rate} Hz, "
                f"page={fmt.page_size}B ({fmt.blocks_per_page} blocks/page)"
            )
        else:
            print("  Audio format: unparsed")

        if song.active_events:
            tracks: dict[tuple[int, int], list] = {}
            max_blk = 0
            for ev in song.active_events:
                tracks.setdefault((ev.track, ev.vtrack), []).append(ev)
                max_blk = max(max_blk, ev.timeline_start_block + ev.block_count)
            sr = song.audio_format.sample_rate if song.audio_format else 44100
            dur = (max_blk * 16) / sr
            track_desc = ", ".join(
                f"T{t}V{v}({len(evs)} ev)" for (t, v), evs in sorted(tracks.items())
            )
            print(f"  Active tracks: {track_desc} (duration={dur:.2f}s)")
        else:
            print("  Active tracks: none")

    return 0


def _decode(
    path: Path,
    output_dir: Path | None = None,
    *,
    split_tracks: bool = True,
) -> int:
    try:
        card_root, songs = inspect_path(path)
    except (OSError, ValueError) as error:
        print(f"microbr-decode: {error}", file=sys.stderr)
        return 2

    out_root = output_dir if output_dir is not None else Path("decoded_wav")
    decoded_count = 0
    for song_info in songs:
        try:
            decoded = decode_song_directory(song_info.directory)
        except (OSError, ValueError) as error:
            print(f"microbr-decode: skipping {song_info.directory.name}: {error}", file=sys.stderr)
            continue

        stem = song_info.directory.stem
        sr = decoded.audio_format.sample_rate
        mix_path = out_root / f"{stem}.wav"
        write_wav_mono_16(mix_path, decoded.mixdown, sr)
        dur = len(decoded.mixdown) / sr
        print(f"Decoded {stem} -> {mix_path} ({dur:.2f}s, {len(decoded.tracks)} track(s))")

        if split_tracks and len(decoded.tracks) > 1:
            for tr in decoded.tracks:
                tr_path = out_root / f"{stem}_T{tr.track}_V{tr.vtrack}.wav"
                write_wav_mono_16(tr_path, tr.samples, sr)
                print(f"  Track {tr.track} V{tr.vtrack} -> {tr_path}")
        decoded_count += 1

    if decoded_count == 0:
        print("microbr-decode: no songs were decoded.", file=sys.stderr)
        return 2
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="microbr-decode",
        description="Inspect and decode BOSS BR / Micro-BR song folders to WAV.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    inspect_parser = subparsers.add_parser(
        "inspect", help="inspect a card directory or one SONG*.BR0 folder"
    )
    inspect_parser.add_argument("path", type=Path)
    decode_parser = subparsers.add_parser(
        "decode", help="decode a song or card directory to 16-bit WAV"
    )
    decode_parser.add_argument("path", type=Path)
    decode_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("decoded_wav"),
        help="output directory for WAV files (default: decoded_wav)",
    )
    decode_parser.add_argument(
        "--no-split-tracks",
        action="store_true",
        help="only write the mixed song WAV without separate per-track WAV files",
    )
    args = parser.parse_args()

    if args.command == "inspect":
        raise SystemExit(_inspect(args.path))

    raise SystemExit(_decode(args.path, args.output, split_tracks=not args.no_split_tracks))
