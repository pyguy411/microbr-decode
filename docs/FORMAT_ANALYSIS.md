# BOSS Micro-BR Card and Audio Format

This document describes the on-disk format of a BOSS Micro-BR memory card as
implemented by `microbr-decode`. The format was reverse engineered for
interoperability with the discontinued Micro-BR recorder; all field offsets
below are understood to apply to the card layout tested (9 songs, Hi-Fi mode,
44.1 kHz).

## Card layout

A card (or backup of one) is a `BR0` directory containing one folder per song,
plus two small card-level files:

```
BR0/
├── CARDPRM.BR1     card parameters
├── DISKINF2.BR0    card identity / song count
├── SONG0000.BR0/
│   ├── ARRANGE3.BR1   arrangement data (BS0 format)
│   ├── EFFECTS3.BR1   effect settings (BS0 format)
│   ├── SONGINF2.BR0   song identity + audio format
│   ├── SONGPRM.BR1    song parameters, hardware ID (BS0 format)
│   ├── TAKE_DAT.BR0   RDAC audio for all tracks
│   ├── TAKE_DT1.BR0   second audio extent (empty in practice on the Micro-BR)
│   ├── TAKE_DT2.BR0   third audio extent
│   └── TAKE_EVT.BR0   track/take event map
├── SONG0001.BR0/
...
```

Every `.BR0` file begins with the 16-byte signature `b"BOSS BR0 Format "`.
`.BR1` files begin with `b"BOSS BS0 BFORMAT"`. The decoder uses these
signatures to validate files.

## SONGINF2.BR0

Fixed 500-byte header. Fields used by the decoder:

| Offset | Size | Meaning                                      |
|--------|------|----------------------------------------------|
| 0x00   | 16   | `BOSS BR0 Format ` signature                 |
| 0x20   | 16   | recorder model string (ASCII, NUL padded)    |
| 0x30   | 16   | song name                                    |
| 0x60   | 1    | sample-rate code (0=48000, 1=44100, 2=32000) |
| 0x61   | 1    | RDAC mode code (see table below)             |

The model string at 0x20 reads `BR-900` on the tested Micro-BR cards,
suggesting the Micro-BR and BR-900 share this container format. The
`SONGPRM.BR1` file carries the hardware ID `MBR` at offset 0x34 (12 bytes).

### RDAC mode codes

| Code | Mode words | Block size | Notes                                     |
|------|------------|------------|-------------------------------------------|
| 0    | 16         | 32 B       | uncompressed 16-bit PCM, 16 samples/block |
| 1    | 8          | 16 B       | RDAC, 16 samples/block                    |
| 2    | 6          | 12 B       | RDAC / MT2, Micro-BR **Hi-Fi**            |
| 3    | 5          | 10 B       | RDAC, 16 samples/block                    |
| 4    | 4          | 8 B        | RDAC, 16 samples/block                    |

Every compressed mode decodes 16 signed 16-bit PCM samples per block, so
compression is 2:1 (mode 8) up to 4:1 (mode 4); Hi-Fi mode 6 is 8:3.

## Page framing in TAKE_DAT.BR0

`TAKE_DAT.BR0` is a sequence of fixed-size pages. For Hi-Fi mode the page
size is 16,384 bytes (0x4000), and every `TAKE_DAT.BR0` is an exact multiple
of that size.

Each page carries 16,368 bytes of audio followed by a 16-byte trailer. For
mode 6 (12 bytes per block) that gives 1,364 complete RDAC blocks per page.
Block boundaries reset at each page start; the trailer is never part of a
block.

The usable bytes per page follow the converter's own table (mode → mask):
mode 4 uses `page & 0xFFF0`, mode 5 `((page/2)/10)*0x14`, mode 6
`((page/2)/12)*0x18`, mode 8 `page & 0xFFE0`, mode 16 `page & 0xFFC0`.

## TAKE_EVT.BR0

The event map links timeline positions to audio extents in `TAKE_DAT.BR0`.

Header at offset 0x30:

| Offset | Type | Meaning                 |
|--------|------|-------------------------|
| 0x30   | u8   | number of tracks        |
| 0x31   | u8   | number of v-tracks      |
| 0x32   | u16  | number of event records |
| 0x34   | u32  | page size (16384)       |
| 0x38   | u32  | unknown                 |
| 0x3C   | u32  | unknown                 |

At offset 0x60 begins the track/v-track list table, `tracks * vtracks`
entries of 8 bytes each: `(head_index, tail_index, count, pad)`, each u16.
A count of 0 means the slot is unused.

Immediately after the list table follow the event records, 0x20 (32) bytes
each, all little-endian:

| Offset | Type | Meaning                                              |
|--------|------|------------------------------------------------------|
| 0x00   | u8   | byte 0 (unknown)                                     |
| 0x01   | u8   | byte 1 (unknown)                                     |
| 0x02   | u8   | flags; bit 0x20 = muted                              |
| 0x03   | u8   | byte 3 (unknown)                                     |
| 0x04   | u16  | take ID                                              |
| 0x06   | u16  | previous event index                                 |
| 0x08   | u16  | next event index (0xFFFF = end)                      |
| 0x0A   | u16  | unknown                                              |
| 0x0C   | u32  | start page (low 16 bits used)                        |
| 0x10   | u32  | data offset, in blocks, within the take's page chain |
| 0x14   | u32  | timeline start, in blocks                            |
| 0x18   | u32  | block count                                          |
| 0x1C   | u32  | unknown                                              |

Each track/v-track slot owns a singly linked chain of event records. Events
are **not** stored in timeline order: punch-in takes and multi-track
recordings place extents out of sequence, so the chain must be followed and
events sorted by timeline start before decoding.

### Mapping a block to a byte position

For event `e`, the i-th audio block (i < block_count) lives at:

```
absolute_block = e.data_offset_blocks + i
page          = e.start_page + (absolute_block // blocks_per_page)
in_page       = absolute_block %  blocks_per_page
byte_offset   = page * page_size + in_page * block_bytes
```

## RDAC block decoding

A compressed block is `mode_words * 2` bytes and expands to 16 signed 16-bit
PCM samples. The decoder (see `rdac_brwc.py`):

1. Unpacks two 32-bit words from interleaved byte positions of the block.
2. Reads a 5-bit scale/selector `s` from the header bits and computes the
   dequantization mask and rounding bias.
3. Dispatches on the pattern family (A–G) selected by the header, extracting
   per-sample delta values with family-specific bit shifts and recombination
   of the two words.
4. Threads a 32-bit predictor anchor `d0` across consecutive blocks of the
   same take; it resets when a take chain starts or a gap in the timeline
   occurs.

Mode code 0 (16 words) is handled as plain 16-bit PCM with no
decompression.

### Event boundary fades

At the start and end of each event the converter applies a linear fade of
`int(sample_rate * 0.005792 * 0.0625)` blocks — 15 blocks (~5.4 ms) at
44.1 kHz — implemented with C-style truncating division.

## Decoder output

Tracks are decoded to mono 16-bit PCM at the song's sample rate. The CLI
writes one WAV per track/v-track plus a summed, clipping-protected mixdown
per song. Songs with a single track use that track as the mixdown directly.

## Files per song

| File         | Typical size       | Role                                  |
|--------------|--------------------|---------------------------------------|
| SONGINF2.BR0 | 500 B              | song identity, sample rate, RDAC mode |
| SONGPRM.BR1  | 516 B              | song parameters, hardware ID          |
| ARRANGE3.BR1 | 3,782 B            | arrangement data                      |
| EFFECTS3.BR1 | 35,984 B           | effect settings                       |
| TAKE_DAT.BR0 | multiple of 16,384 | RDAC audio                            |
| TAKE_EVT.BR0 | 64,608 B           | event map                             |
| TAKE_DT1/DT2 | 0 B                | unused audio extents                  |
