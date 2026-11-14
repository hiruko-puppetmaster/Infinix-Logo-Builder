#!/usr/bin/env python3
import os
import struct
import zlib
import argparse
import numpy as np
from PIL import Image

MTK_MAGIC = b"\x88\x16\x88\x58"
MTK_HEADER_SIZE = 512
TARGET_W = 1080
TARGET_H = 2460

def clean_and_convert_bgra8888(img):
    """Clean near-black JPEG artifacts so zlib compresses smaller than stock block size, then convert to BGRA8888."""
    img = img.convert("RGBA")
    arr = np.array(img)
    mask_black = (arr[:, :, 0] < 18) & (arr[:, :, 1] < 18) & (arr[:, :, 2] < 18)
    arr[mask_black] = [0, 0, 0, 255]
    arr[~mask_black, :3] = (arr[~mask_black, :3] // 4) * 4
    arr[:, :, 3] = 255
    clean_img = Image.fromarray(arr, "RGBA")
    r, g, b, a = clean_img.split()
    return Image.merge("RGBA", (b, g, r, a)).tobytes()

def rgb888_to_rgb565_le(img):
    """Convert PIL Image to little-endian 16-bit RGB565 raw bytes."""
    img = img.convert("RGB")
    arr = np.array(img)
    mask_black = (arr[:, :, 0] < 18) & (arr[:, :, 1] < 18) & (arr[:, :, 2] < 18)
    arr[mask_black] = [0, 0, 0]
    r = (arr[:, :, 0] >> 3).astype(np.uint16)
    g = (arr[:, :, 1] >> 2).astype(np.uint16)
    b = (arr[:, :, 2] >> 3).astype(np.uint16)
    rgb565 = (r << 11) | (g << 5) | b
    return rgb565.astype("<u2").tobytes()

def parse_mtk_sections(data):
    """Locate all 512-byte MediaTek mkimage headers (logo, cert1, cert2)."""
    sections = []
    pos = 0
    while pos <= len(data) - MTK_HEADER_SIZE:
        if data[pos:pos + 4] == MTK_MAGIC:
            dsize = struct.unpack_from("<I", data, pos + 4)[0]
            raw_name = data[pos + 8:pos + 40].split(b"\x00", 1)[0]
            name = raw_name.decode("ascii", errors="ignore")
            if name in ("logo", "cert1", "cert2") and dsize > 0:
                sections.append((pos, name, dsize))
                pos += MTK_HEADER_SIZE + dsize
                continue
        pos += 1
    return sections

def main():
    parser = argparse.ArgumentParser(description="Safely unpack and repack Infinix MediaTek logo.bin")
    parser.add_argument("--logo", required=True, help="Path to stock logo.bin")
    parser.add_argument("--image", required=True, help="Path to custom 1080x2460 PNG/JPG image")
    parser.add_argument("--out", default="logo_modified.bin", help="Output full logo.bin path")
    parser.add_argument("--out-fastboot", default="logo_fastboot.bin", help="Output trimmed fastboot logo.bin path")
    parser.add_argument("--unpack-only", action="store_true", help="Extract PNG previews only")
    args = parser.parse_args()

    with open(args.logo, "rb") as f:
        orig_data = f.read()

    orig_file_size = len(orig_data)
    sections = parse_mtk_sections(orig_data)
    print(f"[*] Total input size: {orig_file_size} bytes")
    for offset, name, dsize in sections:
        print(f"    Found MTK section '{name}' at offset {offset:#x} (dsize={dsize} bytes, end={offset + MTK_HEADER_SIZE + dsize:#x})")

    if not sections or sections[0][0] != 0 or sections[0][1] != "logo":
        raise RuntimeError("Stock file does not start with a valid 512-byte MTK 'logo' header.")

    _, _, logo_section_dsize = sections[0]
    logo_mtk_header = bytearray(orig_data[:MTK_HEADER_SIZE])
    payload_start = MTK_HEADER_SIZE
    payload_end = MTK_HEADER_SIZE + logo_section_dsize

    # Everything after the logo section (alignment bytes + cert1 + cert2 + partition padding)
    trailing_footer = orig_data[payload_end:]
    cert2_end = sections[-1][0] + MTK_HEADER_SIZE + sections[-1][2]

    payload = orig_data[payload_start:payload_end]
    num_blocks = struct.unpack_from("<I", payload, 0)[0]
    declared_payload_size = struct.unpack_from("<I", payload, 4)[0]
    offsets = [struct.unpack_from("<I", payload, 8 + i * 4)[0] for i in range(num_blocks)]

    print(f"[*] Logo payload contains {num_blocks} image blocks (declared size: {declared_payload_size} bytes)")

    os.makedirs("extracted", exist_ok=True)
    comp_blocks = []
    raw_blocks = []
    rgb565_size = TARGET_W * TARGET_H * 2
    bgra8888_size = TARGET_W * TARGET_H * 4

    for i in range(num_blocks):
        start = offsets[i]
        end = offsets[i + 1] if i + 1 < num_blocks else declared_payload_size
        comp_chunk = payload[start:end]
        raw = zlib.decompress(comp_chunk)
        comp_blocks.append(comp_chunk)
        raw_blocks.append(raw)

        label = "icon/other"
        if len(raw) == rgb565_size:
            label = f"RGB565 {TARGET_W}x{TARGET_H}"
        elif len(raw) == bgra8888_size:
            label = f"BGRA8888 {TARGET_W}x{TARGET_H}"

        print(f"    Block [{i:02d}]: offset={start:#x}, comp={len(comp_chunk)}B, raw={len(raw)}B ({label})")

        if len(raw) in (rgb565_size, bgra8888_size) and i in (0, 1, 2, 3, 37, 38, 60):
            if len(raw) == bgra8888_size:
                b, g, r, a = Image.frombytes("RGBA", (TARGET_W, TARGET_H), raw).split()
                preview = Image.merge("RGBA", (r, g, b, a))
                preview.save(f"extracted/block_{i:02d}.png")

    if args.unpack_only:
        print("[*] Unpack-only complete. Previews saved in extracted/.")
        return

    primary_idx = 0
    primary_raw_bytes = raw_blocks[primary_idx]
    matching_indices = [i for i, r in enumerate(raw_blocks) if r == primary_raw_bytes]
    print(f"[*] Primary boot splash is Block [{primary_idx:02d}]. Identical blocks to update: {matching_indices}")

    custom_img = Image.open(args.image)
    if custom_img.size != (TARGET_W, TARGET_H):
        print(f"[*] Resizing replacement image from {custom_img.size} to ({TARGET_W}, {TARGET_H})")
        custom_img = custom_img.resize((TARGET_W, TARGET_H), Image.Resampling.LANCZOS)

    if len(primary_raw_bytes) == bgra8888_size:
        new_raw = clean_and_convert_bgra8888(custom_img)
    elif len(primary_raw_bytes) == rgb565_size:
        new_raw = rgb888_to_rgb565_le(custom_img)
    else:
        raise RuntimeError("Unexpected primary block byte length.")

    assert len(new_raw) == len(primary_raw_bytes), "Raw byte count mismatch!"
    new_comp = zlib.compress(new_raw, level=9)
    print(f"[*] Compressed new splash to {len(new_comp)} bytes (original was {len(comp_blocks[primary_idx])} bytes)")

    for idx in matching_indices:
        raw_blocks[idx] = new_raw
        comp_blocks[idx] = new_comp

    # Rebuild offset table keeping untouched blocks bit-for-bit identical
    table_size = 8 + (num_blocks * 4)
    new_offsets = []
    cursor = table_size
    for cb in comp_blocks:
        new_offsets.append(cursor)
        cursor += len(cb)

    new_declared_payload_size = cursor
    header_table = bytearray(table_size)
    struct.pack_into("<I", header_table, 0, num_blocks)
    struct.pack_into("<I", header_table, 4, new_declared_payload_size)
    for i, off in enumerate(new_offsets):
        struct.pack_into("<I", header_table, 8 + i * 4, off)

    repacked_payload = bytes(header_table) + b"".join(comp_blocks)

    if len(repacked_payload) > logo_section_dsize:
        raise RuntimeError(
            f"Repacked payload ({len(repacked_payload)}B) exceeds original logo dsize ({logo_section_dsize}B)! "
            "Refusing to shift cert1/cert2 offsets."
        )

    padding_len = logo_section_dsize - len(repacked_payload)
    print(f"[*] Repacked payload ({len(repacked_payload)}B) fits inside original dsize ({logo_section_dsize}B). Padding {padding_len} zero bytes.")
    repacked_payload += b"\x00" * padding_len

    # Assemble final binary with untouched MTK header and untouched cert1/cert2 footer at exact original offsets
    final_bin = bytes(logo_mtk_header) + repacked_payload + trailing_footer
    assert len(final_bin) == orig_file_size, "Final file size mismatch!"

    with open(args.out, "wb") as f:
        f.write(final_bin)

    if args.out_fastboot:
        with open(args.out_fastboot, "wb") as f:
            f.write(final_bin[:cert2_end])

    # Round-trip verification
    v_sections = parse_mtk_sections(final_bin)
    assert v_sections == sections, f"MTK section offsets changed! {v_sections} vs {sections}"

    v_payload = final_bin[MTK_HEADER_SIZE:MTK_HEADER_SIZE + logo_section_dsize]
    v_num = struct.unpack_from("<I", v_payload, 0)[0]
    v_total = struct.unpack_from("<I", v_payload, 4)[0]
    v_offs = [struct.unpack_from("<I", v_payload, 8 + i * 4)[0] for i in range(v_num)]

    for i in range(v_num):
        s = v_offs[i]
        e = v_offs[i + 1] if i + 1 < v_num else v_total
        d = zlib.decompress(v_payload[s:e])
        assert len(d) == len(raw_blocks[i]), f"Block {i} verification failed!"

    print(f"[SUCCESS] Verified all {v_num} blocks and preserved exact cert1/cert2 offsets: {v_sections}")
    print(f"[SUCCESS] Saved full partition image: {args.out} ({len(final_bin)} bytes)")
    if args.out_fastboot:
        print(f"[SUCCESS] Saved trimmed fastboot image: {args.out_fastboot} ({cert2_end} bytes)")

if __name__ == "__main__":
    main()
