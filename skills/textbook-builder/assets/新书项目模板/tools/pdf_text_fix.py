#!/usr/bin/env python3
"""
Canonicalize PDF ToUnicode CMap streams produced by macOS Chrome/Skia:
1. Parses full CMap grammar: `beginbfchar..endbfchar` and `beginbfrange..endbfrange`
   (both sequential range and array forms), supporting 1- to 4-byte (2- to 8-hex-digit)
   source codes (covering both 4-hex CID Songti/Heiti subsets and 2-hex single-byte PingFang SVG subsets).
2. Fixes Apple Songti.ttc off-by-one GID bug: maps <05D8> <2F1C> -> <05D8> <53E3> (口)
   unconditionally in Songti/STSong CMap subsets (and whenever 05D8->2F1C appears without
   a distinct 53E3 mapping), eliminating the "口径 -> 又径" defect even in small subsets
   that do not contain "又" (U+53C8).
3. Canonicalizes ALL Kangxi Radicals (U+2F00..U+2FDF) and CJK Radicals Supplement
   (U+2E80..U+2EFF) to standard CJK Unified Ideographs (U+4E00..U+9FFF).
4. Recomputes /Length and rebuilds a spec-valid PDF xref table & startxref, then self-verifies
   that zero U+2E80..U+2FDF mappings remain across all CMap streams.
"""
import re
import sys
import unicodedata
import zlib
from pathlib import Path

# Comprehensive CJK Radicals Supplement (U+2E80..U+2EF3) -> canonical CJK Unified Ideographs
CJK_RADICAL_SUPP_MAP = {
    0x2E81: 0x5382,  # 厂
    0x2E84: 0x4E59,  # 乙
    0x2E88: 0x5200,  # 刀
    0x2E8B: 0x353E,  # ⺋
    0x2E8C: 0x5C0F,  # 小
    0x2E8E: 0x5C22,  # 尢
    0x2E95: 0x5F50,  # 彐
    0x2E97: 0x5FC3,  # 心
    0x2E98: 0x624C,  # 扌
    0x2E99: 0x6535,  # 攵
    0x2E9B: 0x65E0,  # 无
    0x2E9F: 0x6BCD,  # 母
    0x2EA0: 0x6C11,  # 民
    0x2EA1: 0x6C35,  # 氵
    0x2EA2: 0x6C3A,  # 氺
    0x2EA3: 0x706C,  # 灬
    0x2EA4: 0x722B,  # 爫
    0x2EA6: 0x4E2C,  # 丬
    0x2EA7: 0x725B,  # 牛
    0x2EA8: 0x72AD,  # 犭
    0x2EAA: 0x758B,  # 疋
    0x2EAB: 0x76EE,  # 目 (⺫)
    0x2EAC: 0x793A,  # 示
    0x2EAD: 0x793B,  # 礻
    0x2EAE: 0x7AF9,  # 竹
    0x2EAF: 0x7CF9,  # 糹
    0x2EB0: 0x7E9F,  # 纟
    0x2EB1: 0x7F52,  # 罒
    0x2EB2: 0x7F51,  # 网
    0x2EB4: 0x7F51,  # 网 (⺴)
    0x2EB6: 0x7F8A,  # 羊
    0x2EB8: 0x7F8B,  # 羋
    0x2EB9: 0x8002,  # 耂
    0x2EBC: 0x8089,  # 肉
    0x2EBE: 0x8279,  # 艹
    0x2EC0: 0x8279,  # 艹
    0x2EC2: 0x8864,  # 衤
    0x2EC3: 0x897F,  # 西
    0x2EC4: 0x897F,  # 西 (⻄)
    0x2EC5: 0x89C1,  # 见 (⻅)
    0x2EC6: 0x89D2,  # 角
    0x2EC8: 0x8BA0,  # 讠
    0x2EC9: 0x8D1D,  # 贝 (⻉)
    0x2ECA: 0x8DB3,  # 足
    0x2ECB: 0x8F66,  # 车 (⻋)
    0x2ECC: 0x8FB6,  # 辶
    0x2ECD: 0x8FB6,  # 辶
    0x2ECF: 0x9091,  # 邑
    0x2ED0: 0x9485,  # 钅
    0x2ED1: 0x9577,  # 長
    0x2ED3: 0x957F,  # 长 (⻓)
    0x2ED4: 0x95E8,  # 门
    0x2ED6: 0x961C,  # 阜
    0x2ED8: 0x9752,  # 青
    0x2ED9: 0x97E6,  # 韦
    0x2EDA: 0x9875,  # 页
    0x2EDB: 0x98CE,  # 风
    0x2EDC: 0x98DE,  # 飞
    0x2EDD: 0x98DF,  # 食
    0x2EE0: 0x9963,  # 饣
    0x2EE2: 0x9A6C,  # 马
    0x2EE4: 0x9B3C,  # 鬼
    0x2EE6: 0x9C7C,  # 鱼
    0x2EE8: 0x9E1F,  # 鸟
    0x2EE9: 0x5364,  # 卤
    0x2EEB: 0x9EA6,  # 麦
    0x2EEC: 0x9EC4,  # 黄
    0x2EED: 0x9F50,  # 齐
    0x2EEE: 0x9F7F,  # 齿
    0x2EEF: 0x9F99,  # 龙
    0x2EF2: 0x9F9F,  # 龟
    0x2EF3: 0x9F9F,  # 龟
}


def canonicalize_codepoint(cp: int) -> int:
    if 0x2F00 <= cp <= 0x2FDF:
        norm = unicodedata.normalize("NFKC", chr(cp))
        if len(norm) == 1 and 0x4E00 <= ord(norm) <= 0x9FFF:
            return ord(norm)
    if cp in CJK_RADICAL_SUPP_MAP:
        return CJK_RADICAL_SUPP_MAP[cp]
    return cp


def canonicalize_utf16_hex(hex_str: str, src_hex: str | None = None, is_songti: bool = False, has_53e3: bool = False) -> tuple[str, int]:
    """Canonicalize a UTF-16BE hex string (4, 8, ... hex chars)."""
    h = hex_str.upper()
    if len(h) == 4:
        cp = int(h, 16)
        # Apple Songti.ttc off-by-one bug: GID 0x05D8 is 口 (U+53E3), mis-emitted as U+2F1C (⼜ -> 又)
        if src_hex is not None and src_hex.upper() == "05D8" and cp == 0x2F1C and (is_songti or not has_53e3):
            return "53E3", 1
        new_cp = canonicalize_codepoint(cp)
        if new_cp != cp:
            return f"{new_cp:04X}", 1
        return h, 0
    if len(h) > 4 and len(h) % 4 == 0:
        out_parts = []
        changed = 0
        for i in range(0, len(h), 4):
            unit = int(h[i:i + 4], 16)
            new_unit = canonicalize_codepoint(unit)
            if new_unit != unit:
                changed += 1
            out_parts.append(f"{new_unit:04X}")
        return "".join(out_parts), changed
    return h, 0


def fix_cmap_text(text: str, is_songti: bool = False) -> tuple[str, int, int]:
    """Parse and canonicalize all beginbfchar and beginbfrange blocks."""
    total_changes = 0
    songti_kou_fixes = 0
    has_53e3 = bool(re.search(r"<[0-9A-Fa-f]{2,8}>\s*<53E3>", text, re.I))

    def fix_bfchar_block(m: re.Match) -> str:
        nonlocal total_changes, songti_kou_fixes
        head, body, tail = m.group(1), m.group(2), m.group(3)

        def repl_entry(em: re.Match) -> str:
            nonlocal total_changes, songti_kou_fixes
            src_hex, ws, dst_hex = em.group(1), em.group(2), em.group(3)
            new_dst, chg = canonicalize_utf16_hex(dst_hex, src_hex=src_hex, is_songti=is_songti, has_53e3=has_53e3)
            if chg:
                total_changes += chg
                if src_hex.upper() == "05D8" and dst_hex.upper() == "2F1C" and new_dst == "53E3":
                    songti_kou_fixes += 1
                return f"<{src_hex}>{ws}<{new_dst}>"
            return em.group(0)

        new_body = re.sub(r"<([0-9A-Fa-f]{2,8})>(\s*)<([0-9A-Fa-f]{4,})>", repl_entry, body)
        return head + new_body + tail

    text = re.sub(r"(beginbfchar\b)(.*?)(\bendbfchar\b)", fix_bfchar_block, text, flags=re.S)

    def fix_bfrange_block(m: re.Match) -> str:
        nonlocal total_changes, songti_kou_fixes
        head, body, tail = m.group(1), m.group(2), m.group(3)

        # Form B: <src1> <src2> [ <u1> <u2> ... ]
        def repl_array(am: re.Match) -> str:
            nonlocal total_changes, songti_kou_fixes
            s1, ws1, s2, ws2, arr_inner = am.group(1), am.group(2), am.group(3), am.group(4), am.group(5)
            start_code = int(s1, 16)
            width = len(s1)
            idx = 0

            def repl_arr_item(im: re.Match) -> str:
                nonlocal idx, total_changes, songti_kou_fixes
                cur_src = f"{start_code + idx:0{width}X}"
                idx += 1
                dst_hex = im.group(1)
                new_dst, chg = canonicalize_utf16_hex(dst_hex, src_hex=cur_src, is_songti=is_songti, has_53e3=has_53e3)
                if chg:
                    total_changes += chg
                    if cur_src.upper() == "05D8" and dst_hex.upper() == "2F1C" and new_dst == "53E3":
                        songti_kou_fixes += 1
                    return f"<{new_dst}>"
                return im.group(0)

            new_inner = re.sub(r"<([0-9A-Fa-f]{4,})>", repl_arr_item, arr_inner)
            return f"<{s1}>{ws1}<{s2}>{ws2}[{new_inner}]"

        new_body = re.sub(
            r"<([0-9A-Fa-f]{2,8})>(\s*)<([0-9A-Fa-f]{2,8})>(\s*)\[(.*?)\]",
            repl_array,
            body,
            flags=re.S,
        )

        # Form A: <src1> <src2> <dst_start>
        def repl_seq(sm: re.Match) -> str:
            nonlocal total_changes, songti_kou_fixes
            s1, ws1, s2, ws2, dst_start = sm.group(1), sm.group(2), sm.group(3), sm.group(4), sm.group(5)
            c1, c2 = int(s1, 16), int(s2, 16)
            width = len(s1)
            if len(dst_start) != 4 or c2 < c1:
                return sm.group(0)
            u0 = int(dst_start, 16)
            # Check if any entry in this range needs canonicalization
            changed_in_range = 0
            mapped_hexes = []
            for offset in range(c2 - c1 + 1):
                cur_src = f"{c1 + offset:0{width}X}"
                cur_dst = f"{u0 + offset:04X}"
                new_dst, chg = canonicalize_utf16_hex(cur_dst, src_hex=cur_src, is_songti=is_songti, has_53e3=has_53e3)
                if chg:
                    changed_in_range += chg
                    if cur_src.upper() == "05D8" and cur_dst == "2F1C" and new_dst == "53E3":
                        songti_kou_fixes += 1
                mapped_hexes.append(f"<{new_dst}>")
            if changed_in_range == 0:
                return sm.group(0)
            total_changes += changed_in_range
            if c1 == c2:
                return f"<{s1}>{ws1}<{s2}>{ws2}{mapped_hexes[0]}"
            return f"<{s1}>{ws1}<{s2}>{ws2}[" + " ".join(mapped_hexes) + "]"

        new_body = re.sub(
            r"<([0-9A-Fa-f]{2,8})>(\s*)<([0-9A-Fa-f]{2,8})>(\s*)<([0-9A-Fa-f]{4,})>",
            repl_seq,
            new_body,
        )
        return head + new_body + tail

    text = re.sub(r"(beginbfrange\b)(.*?)(\bendbfrange\b)", fix_bfrange_block, text, flags=re.S)
    return text, total_changes, songti_kou_fixes


def scan_cmap_radicals(text: str) -> list[tuple[str, str]]:
    """Return any remaining U+2E80..U+2FDF target mappings across all bfchar/bfrange entries."""
    hits = []
    for blk in re.findall(r"beginbfchar\b(.*?)\bendbfchar\b", text, flags=re.S):
        for src, dst in re.findall(r"<([0-9A-Fa-f]{2,8})>\s*<([0-9A-Fa-f]{4,})>", blk):
            for i in range(0, len(dst), 4):
                cp = int(dst[i:i + 4], 16)
                if 0x2E80 <= cp <= 0x2FDF:
                    hits.append((src.upper(), f"U+{cp:04X}"))
    for blk in re.findall(r"beginbfrange\b(.*?)\bendbfrange\b", text, flags=re.S):
        for s1, s2, arr in re.findall(r"<([0-9A-Fa-f]{2,8})>\s*<([0-9A-Fa-f]{2,8})>\s*\[(.*?)\]", blk, flags=re.S):
            c1 = int(s1, 16)
            for idx, dst in enumerate(re.findall(r"<([0-9A-Fa-f]{4,})>", arr)):
                for i in range(0, len(dst), 4):
                    cp = int(dst[i:i + 4], 16)
                    if 0x2E80 <= cp <= 0x2FDF:
                        hits.append((f"{c1 + idx:0{len(s1)}X}", f"U+{cp:04X}"))
        for s1, s2, dst in re.findall(r"<([0-9A-Fa-f]{2,8})>\s*<([0-9A-Fa-f]{2,8})>\s*<([0-9A-Fa-f]{4})>", blk):
            c1, c2, u0 = int(s1, 16), int(s2, 16), int(dst, 16)
            for off in range(max(0, c2 - c1 + 1)):
                cp = u0 + off
                if 0x2E80 <= cp <= 0x2FDF:
                    hits.append((f"{c1 + off:0{len(s1)}X}", f"U+{cp:04X}"))
    return hits


def extract_stream_span(obj_body: bytes) -> tuple[re.Match, bytes, bytes, int, int] | None:
    """
    Spec-compliant (ISO 32000-1 §7.3.8.1) PDF stream extraction using exact /Length bytes
    so compressed streams ending in 0x0D (\\r) are never truncated by \\r?\\nendstream.
    Returns (dict_match, dict_bytes, stream_bytes, stream_block_start, stream_block_end).
    """
    dm = re.search(rb"(<<.*?>>)\s*stream(?:\r\n|\n)", obj_body, re.S)
    if not dm:
        return None
    dict_bytes = dm.group(1)
    lm = re.search(rb"/Length\s+(\d+)", dict_bytes)
    s_start = dm.end()
    if lm:
        length = int(lm.group(1))
        stream_bytes = obj_body[s_start:s_start + length]
        es = re.search(rb"\r?\n?endstream", obj_body[s_start + length:])
        if not es:
            return None
        end_pos = s_start + length + es.end()
        return dm, dict_bytes, stream_bytes, dm.start(), end_pos
    es = re.search(rb"\r?\nendstream", obj_body[s_start:])
    if not es:
        return None
    return dm, dict_bytes, obj_body[s_start:s_start + es.start()], dm.start(), s_start + es.end()


def canonicalize_pdf(pdf_path: Path) -> dict:
    raw = pdf_path.read_bytes()
    xref_pos = raw.rfind(b"\nxref\n")
    if xref_pos == -1:
        xref_pos = raw.rfind(b"\r\nxref\r\n")
    assert xref_pos != -1, "Classic xref table not found in PDF"

    body = raw[:xref_pos + 1]
    trailer_part = raw[xref_pos:]
    tr_m = re.search(rb"trailer\s*(<<.*?>>)\s*startxref", trailer_part, re.S)
    assert tr_m, "PDF trailer dictionary not found"
    trailer_dict = tr_m.group(1)

    obj_pattern = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)endobj", re.S)
    first_obj = obj_pattern.search(body)
    assert first_obj, "No PDF objects found"
    header = body[:first_obj.start()]

    # Pass 1: map ToUnicode object number -> BaseFont/FontName so Songti subsets are known explicitly
    tounicode_to_font: dict[int, str] = {}
    for m in obj_pattern.finditer(body):
        ob = m.group(3)
        if b"/ToUnicode" in ob:
            tu = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", ob)
            bf = re.search(rb"/BaseFont\s*/([^\s/<>\[\]()]+)", ob)
            if tu:
                tounicode_to_font[int(tu.group(1))] = bf.group(1).decode("latin1", "ignore") if bf else "Type3"

    out_chunks = [header]
    offsets = {}
    cur_offset = len(header)
    cmap_streams_total = 0
    cmap_streams_fixed = 0
    total_mappings_fixed = 0
    songti_kou_total = 0
    remaining_radicals = []

    for m in obj_pattern.finditer(body):
        obj_num = int(m.group(1))
        gen_num = int(m.group(2))
        obj_body = m.group(3)

        sp = extract_stream_span(obj_body)
        if sp:
            _dm, dict_bytes, stream_bytes, block_start, block_end = sp
            if b"/FlateDecode" in dict_bytes:
                is_tounicode_obj = obj_num in tounicode_to_font
                try:
                    dec = zlib.decompress(stream_bytes)
                except Exception as exc:
                    if is_tounicode_obj:
                        raise RuntimeError(f"Failed to decompress ToUnicode CMap obj {obj_num}: {exc}") from exc
                    dec = None
                if dec and b"begincmap" in dec:
                    cmap_streams_total += 1
                    font_name = tounicode_to_font.get(obj_num, "")
                    is_songti = ("songti" in font_name.lower()) or ("stsong" in font_name.lower())
                    dec_str = dec.decode("latin1")
                    fixed_str, n_chg, kou_chg = fix_cmap_text(dec_str, is_songti=is_songti)
                    rem = scan_cmap_radicals(fixed_str)
                    if rem:
                        remaining_radicals.append((obj_num, font_name, rem))
                    if n_chg > 0:
                        cmap_streams_fixed += 1
                        total_mappings_fixed += n_chg
                        songti_kou_total += kou_chg
                        new_comp = zlib.compress(fixed_str.encode("latin1"))
                        new_dict = re.sub(
                            rb"/Length\s+\d+",
                            f"/Length {len(new_comp)}".encode("ascii"),
                            dict_bytes,
                        )
                        obj_body = (
                            obj_body[:block_start]
                            + new_dict
                            + b"\nstream\n"
                            + new_comp
                            + b"\nendstream"
                            + obj_body[block_end:]
                        )

        obj_bytes = f"{obj_num} {gen_num} obj".encode("ascii") + obj_body + b"endobj\n"
        offsets[obj_num] = cur_offset
        out_chunks.append(obj_bytes)
        cur_offset += len(obj_bytes)

    assert not remaining_radicals, f"Unresolved CMap radicals remain: {remaining_radicals}"

    max_obj = max(offsets.keys())
    xref_start = cur_offset
    xref_lines = [b"xref\n", f"0 {max_obj + 1}\n".encode("ascii"), b"0000000000 65535 f \n"]
    for i in range(1, max_obj + 1):
        if i in offsets:
            xref_lines.append(f"{offsets[i]:010d} 00000 n \n".encode("ascii"))
        else:
            xref_lines.append(b"0000000000 65535 f \n")

    new_trailer = re.sub(
        rb"/Size\s+\d+",
        f"/Size {max_obj + 1}".encode("ascii"),
        trailer_dict,
    )
    out_chunks.extend(xref_lines)
    out_chunks.append(b"trailer\n" + new_trailer + b"\nstartxref\n" + f"{xref_start}\n%%EOF\n".encode("ascii"))

    pdf_path.write_bytes(b"".join(out_chunks))
    return {
        "cmap_streams_total": cmap_streams_total,
        "cmap_streams_fixed": cmap_streams_fixed,
        "total_mappings_fixed": total_mappings_fixed,
        "songti_kou_fixes": songti_kou_total,
        "remaining_radicals": len(remaining_radicals),
        "objects": len(offsets),
        "size": pdf_path.stat().st_size,
    }


if __name__ == "__main__":
    p = Path(sys.argv[1]).resolve()
    res = canonicalize_pdf(p)
    print(
        f"Canonicalized PDF ToUnicode CMaps: {p.name} | "
        f"total_cmaps={res['cmap_streams_total']} | streams_fixed={res['cmap_streams_fixed']} | "
        f"mappings_fixed={res['total_mappings_fixed']} | songti_kou_fixes={res['songti_kou_fixes']} | "
        f"remaining_radicals={res['remaining_radicals']} | objs={res['objects']} | bytes={res['size']}"
    )
