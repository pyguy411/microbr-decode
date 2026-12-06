# microbr-decode

A pure-Python decoder for audio recorded on the **BOSS Micro-BR** digital
recorder. It reads a memory-card backup (the `BR0` folder containing
`SONG000X.BR0` folders and their `TAKE_DAT.BR0` / `TAKE_EVT.BR0` files),
decodes Roland's proprietary RDAC audio, and writes standard 16-bit 44.1 kHz
WAV files — a mixdown per song plus per-track stems.

Not affiliated with, endorsed by, or sponsored by Roland Corporation or BOSS.
Use it to decode your own recordings.

Tested with files recorded on the **BOSS Micro-BR**. The song headers on a
Micro-BR card identify themselves as `BR-900`, which suggests the two
recorders share the same file format, so it may also work on BR-900 card
backups — untested. Other BR-family or VS-family devices are also untested
and probably won't work as-is.

## Status

WORKING. Verified against all 9 songs of a full Micro-BR card: 19 WAV files
(mixdowns + stems), zero sample mismatches, zero wraparound artifacts.

Supports RDAC `mode_words` 4–8 and 16 (including uncompressed 16-bit PCM),
with the 16 KB page framing, multi-track event mapping, and punch-in take
chains the Micro-BR uses. The format was reverse engineered for
interoperability with recordings made by the (discontinued) Micro-BR and,
likely, the related BR-900. Other devices are untested and probably won't
work as-is.

## Installation

From PyPI:

```bash
uv tool install microbr-decode
# or
pipx install microbr-decode
# or
pip install microbr-decode
```

From source:

```bash
uv sync
```

All three make a `microbr-decode` script available on your PATH.

## Usage

Inspect a card backup:

```bash
microbr-decode inspect path/to/BR0
```

Decode every song (mixdowns to `output_dir/SONG000X.wav`, stems to
`output_dir/SONG000X-track1.wav`, etc.):

```bash
microbr-decode decode path/to/BR0 -o output_dir
```

Decode a single song:

```bash
microbr-decode decode path/to/BR0/SONG0000.BR0 -o output_dir
```

Use `--no-split-tracks` to write only the mixdown per song.

No dependencies beyond Python 3.10+.

## What's inside a Micro-BR card

```
BR0/
├── CARDPRM.BR1
├── DISKINF2.BR0
├── SONG0000.BR0/
│   ├── ARRANGE3.BR1
│   ├── EFFECTS3.BR1
│   ├── SONGINF2.BR0
│   ├── SONGPRM.BR1
│   ├── TAKE_DAT.BR0      <- RDAC audio (16 KB pages)
│   ├── TAKE_DT1.BR0
│   ├── TAKE_DT2.BR0
│   └── TAKE_EVT.BR0      <- track/take event map
├── SONG0001.BR0/
...
```

## Development

```bash
uv sync
uv run python -m unittest discover -s tests -v
uv build
```

## License

MIT — see [LICENSE](LICENSE).

## Background

The Micro-BR stores audio in Roland's proprietary RDAC compression inside a
16 KB-paged container. Details of the reverse engineering are in
[docs/FORMAT_ANALYSIS.md](docs/FORMAT_ANALYSIS.md). Related prior art:
[randygordon/rdac](https://github.com/randygordon/rdac) (C/Go decoders for
Roland VS recorders).
