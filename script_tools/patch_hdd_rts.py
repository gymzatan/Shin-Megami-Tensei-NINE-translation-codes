# -*- coding: utf-8 -*-
"""
Patch RTSScript.bin inside the xemu Xbox HDD (qcow2 + FATX).

Usage:
    python patch_hdd_rts.py <new_rts_file> --hdd <qcow2_path>
"""
import argparse
import struct
import sys
from pathlib import Path

# ── qcow2 helpers ──

def parse_qcow2_header(f):
    f.seek(0)
    hdr = f.read(104)
    magic = struct.unpack_from('>I', hdr, 0)[0]
    if magic != 0x514649FB:
        raise ValueError(f'Not a qcow2 file (magic=0x{magic:08X})')
    version = struct.unpack_from('>I', hdr, 4)[0]
    cluster_bits = struct.unpack_from('>I', hdr, 20)[0]
    size = struct.unpack_from('>Q', hdr, 24)[0]
    l1_size = struct.unpack_from('>I', hdr, 36)[0]
    l1_offset = struct.unpack_from('>Q', hdr, 40)[0]
    return {
        'version': version,
        'cluster_bits': cluster_bits,
        'cluster_size': 1 << cluster_bits,
        'disk_size': size,
        'l1_size': l1_size,
        'l1_offset': l1_offset,
    }


def read_l1_table(f, hdr):
    f.seek(hdr['l1_offset'])
    raw = f.read(hdr['l1_size'] * 8)
    return [struct.unpack_from('>Q', raw, i * 8)[0] for i in range(hdr['l1_size'])]


L2_CACHE = {}

def virt_to_phys(f, hdr, l1, virt_offset):
    """Translate virtual offset → physical offset in qcow2. Returns None if unallocated."""
    cs = hdr['cluster_size']
    l2_entries = cs // 8
    l1_idx = virt_offset // (cs * l2_entries)
    l2_idx = (virt_offset // cs) % l2_entries
    in_cluster = virt_offset % cs

    if l1_idx >= len(l1):
        return None
    l2_phys = l1[l1_idx] & 0x00FFFFFFFFFFFE00  # mask off flags
    if l2_phys == 0:
        return None

    if l2_phys not in L2_CACHE:
        f.seek(l2_phys)
        raw = f.read(cs)
        L2_CACHE[l2_phys] = raw
    raw = L2_CACHE[l2_phys]

    entry = struct.unpack_from('>Q', raw, l2_idx * 8)[0]
    data_phys = entry & 0x00FFFFFFFFFFFE00
    if data_phys == 0:
        return None
    return data_phys + in_cluster


def read_virtual(f, hdr, l1, virt_offset, length):
    """Read `length` bytes from virtual address."""
    cs = hdr['cluster_size']
    result = bytearray()
    while len(result) < length:
        remaining = length - len(result)
        cur_virt = virt_offset + len(result)
        in_cluster = cur_virt % cs
        chunk = min(remaining, cs - in_cluster)
        phys = virt_to_phys(f, hdr, l1, cur_virt)
        if phys is None:
            result.extend(b'\x00' * chunk)
        else:
            f.seek(phys)
            result.extend(f.read(chunk))
    return bytes(result)


def write_virtual(f, hdr, l1, virt_offset, data):
    """Write `data` to virtual address. All clusters must be allocated."""
    cs = hdr['cluster_size']
    written = 0
    while written < len(data):
        cur_virt = virt_offset + written
        in_cluster = cur_virt % cs
        chunk = min(len(data) - written, cs - in_cluster)
        phys = virt_to_phys(f, hdr, l1, cur_virt)
        if phys is None:
            raise RuntimeError(f'Virtual offset 0x{cur_virt:X} is unallocated, cannot write')
        f.seek(phys)
        f.write(data[written:written + chunk])
        written += chunk


# ── FATX helpers ──

FATX_DIR_ENTRY_SIZE = 64
FAT_ENTRY_END_16 = 0xFFFF
FAT_ENTRY_FREE_16 = 0x0000
FAT_ENTRY_END_32 = 0xFFFFFFFF
FAT_ENTRY_FREE_32 = 0x00000000


def parse_fatx_partition(f, hdr, l1, part_virt):
    """Parse FATX partition header at virtual offset `part_virt`."""
    header = read_virtual(f, hdr, l1, part_virt, 0x1000)
    magic = header[:4]
    if magic != b'FATX':
        raise ValueError(f'Not a FATX partition at 0x{part_virt:X} (magic={magic!r})')
    volume_id = struct.unpack_from('<I', header, 4)[0]
    cluster_sectors = struct.unpack_from('<I', header, 8)[0]
    cluster_size = cluster_sectors * 512
    fat_copies = struct.unpack_from('<H', header, 12)[0]
    return {
        'volume_id': volume_id,
        'cluster_size': cluster_size,
        'fat_copies': fat_copies,
    }


def scan_fatx_directory(f, hdr, l1, dir_virt, max_entries=256):
    """Read directory entries from virtual address."""
    entries = []
    raw = read_virtual(f, hdr, l1, dir_virt, max_entries * FATX_DIR_ENTRY_SIZE)
    for i in range(max_entries):
        off = i * FATX_DIR_ENTRY_SIZE
        name_len = raw[off]
        if name_len == 0x00 or name_len == 0xFF:
            if name_len == 0xFF:
                continue  # deleted entry
            break  # end of directory
        if name_len > 42:
            continue
        attr = raw[off + 1]
        name = raw[off + 2: off + 2 + name_len]
        try:
            name_str = name.decode('ascii')
        except UnicodeDecodeError:
            name_str = name.hex()
        first_cluster = struct.unpack_from('<I', raw, off + 0x2C)[0]
        file_size = struct.unpack_from('<I', raw, off + 0x30)[0]
        entries.append({
            'index': i,
            'virt_offset': dir_virt + off,
            'name_len': name_len,
            'attr': attr,
            'name': name_str,
            'first_cluster': first_cluster,
            'file_size': file_size,
            'is_dir': bool(attr & 0x10),
        })
    return entries


def read_fat_chain(f, hdr, l1, fat_virt, first_cluster, fat_bits, max_clusters=4096):
    """Follow FAT chain from first_cluster. Returns list of cluster numbers."""
    chain = []
    cur = first_cluster
    for _ in range(max_clusters):
        if fat_bits == 16:
            if cur == 0 or cur >= 0xFFF0:
                break
        else:
            if cur == 0 or cur >= 0xFFFFFFF0:
                break
        chain.append(cur)
        entry_size = 2 if fat_bits == 16 else 4
        entry_virt = fat_virt + cur * entry_size
        raw = read_virtual(f, hdr, l1, entry_virt, entry_size)
        if fat_bits == 16:
            cur = struct.unpack_from('<H', raw, 0)[0]
        else:
            cur = struct.unpack_from('<I', raw, 0)[0]
    return chain


def write_fat_entry(f, hdr, l1, fat_virt, cluster_num, value, fat_bits):
    entry_size = 2 if fat_bits == 16 else 4
    entry_virt = fat_virt + cluster_num * entry_size
    if fat_bits == 16:
        data = struct.pack('<H', value & 0xFFFF)
    else:
        data = struct.pack('<I', value & 0xFFFFFFFF)
    write_virtual(f, hdr, l1, entry_virt, data)


def cluster_to_virt(data_area_virt, cluster_num, fatx_cluster_size):
    """Convert FATX cluster number to virtual offset in qcow2."""
    return data_area_virt + (cluster_num - 1) * fatx_cluster_size


# ── Main ──

def main():
    ap = argparse.ArgumentParser(description='Patch RTSScript.bin in Xbox HDD qcow2')
    ap.add_argument('new_rts', type=Path, help='Path to new RTSScript.bin')
    ap.add_argument('--hdd', type=Path, required=True,
                    help='Path to the xemu HDD qcow2 image')
    ap.add_argument('--dry-run', action='store_true', help='Read-only, do not write')
    args = ap.parse_args()

    if not args.new_rts.exists():
        print(f'Error: {args.new_rts} not found')
        sys.exit(1)

    new_data = args.new_rts.read_bytes()
    print(f'New RTSScript.bin: {len(new_data)} bytes')

    mode = 'rb' if args.dry_run else 'r+b'
    with open(args.hdd, mode) as f:
        # Parse qcow2
        qhdr = parse_qcow2_header(f)
        print(f'qcow2: version={qhdr["version"]}, cluster={qhdr["cluster_size"]}B, disk={qhdr["disk_size"]/(1<<30):.1f}GB')
        l1 = read_l1_table(f, qhdr)

        # Xbox HDD partition layout (standard):
        # Config: 0x00000 - 0x7FFFF (512 KB)
        # C:      0x80000 - ...
        PART_C_VIRT = 0x80000

        # Parse FATX header
        fatx = parse_fatx_partition(f, qhdr, l1, PART_C_VIRT)
        fatx_cs = fatx['cluster_size']
        print(f'FATX C: cluster_size={fatx_cs}, volume_id=0x{fatx["volume_id"]:08X}')

        # FAT and data area offsets
        FAT_VIRT = PART_C_VIRT + 0x1000
        DATA_VIRT = PART_C_VIRT + 0x19000

        # Determine FAT entry size: partitions < 64K clusters use 16-bit
        # C partition: estimate total clusters from data area to end of partition
        # Xbox C partition is small, typically 16-bit FAT
        # Read first FAT entry to auto-detect
        fat_test = read_virtual(f, qhdr, l1, FAT_VIRT, 8)
        # Heuristic: if 32-bit interpretation gives huge values, it's 16-bit
        val32 = struct.unpack_from('<I', fat_test, 0)[0]
        # For the first cluster (root dir), the FAT entry should be end-of-chain or next
        if val32 > 0x10000 and val32 != 0xFFFFFFFF:
            fat_bits = 16
        elif val32 == 0xFFFF or val32 == 0xFFFE:
            fat_bits = 16
        else:
            fat_bits = 32
        # Actually: read the total FAT area size and calculate
        fat_area_size = DATA_VIRT - FAT_VIRT  # 0x18000 = 98304 bytes
        # If 16-bit: 98304/2 = 49152 clusters, each 16KB = 768 MB (plausible for C)
        # If 32-bit: 98304/4 = 24576 clusters, each 16KB = 384 MB
        # Xbox C partition is typically 500 MB, so 16-bit (49152 clusters) is more likely
        fat_bits = 16
        print(f'FAT: {fat_bits}-bit, area={fat_area_size} bytes')

        # Read root directory (cluster 1)
        root_dir_virt = cluster_to_virt(DATA_VIRT, 1, fatx_cs)
        entries = scan_fatx_directory(f, qhdr, l1, root_dir_virt, max_entries=512)
        print(f'Root directory: {len(entries)} entries')
        for e in entries:
            flag = 'D' if e['is_dir'] else 'F'
            print(f'  [{flag}] {e["name"]:<30s} cluster={e["first_cluster"]:5d} size={e["file_size"]:10d}')

        # Find RTSScript.bin - it might be in a subdirectory
        # Xbox caches to TDATA or UDATA or root of C: — search recursively
        target_name = 'RTSScript.bin'
        found = None

        def search_dir(dir_virt, depth=0, path=''):
            nonlocal found
            if found or depth > 5:
                return
            ents = scan_fatx_directory(f, qhdr, l1, dir_virt, max_entries=512)
            for e in ents:
                epath = path + '/' + e['name']
                if not e['is_dir'] and e['name'].lower() == target_name.lower():
                    found = (e, epath)
                    return
                if e['is_dir'] and e['first_cluster'] > 0:
                    sub_virt = cluster_to_virt(DATA_VIRT, e['first_cluster'], fatx_cs)
                    search_dir(sub_virt, depth + 1, epath)

        search_dir(root_dir_virt, path='C:')

        if not found:
            print(f'ERROR: {target_name} not found on HDD C partition')
            sys.exit(1)

        entry, fpath = found
        print(f'\nFound: {fpath}')
        print(f'  first_cluster={entry["first_cluster"]}, file_size={entry["file_size"]}')

        # Read FAT chain
        chain = read_fat_chain(f, qhdr, l1, FAT_VIRT, entry['first_cluster'], fat_bits)
        print(f'  FAT chain: {len(chain)} clusters ({len(chain) * fatx_cs} bytes capacity)')

        # Verify by reading current content
        old_data = bytearray()
        for c in chain:
            cv = cluster_to_virt(DATA_VIRT, c, fatx_cs)
            old_data.extend(read_virtual(f, qhdr, l1, cv, fatx_cs))
        old_data = bytes(old_data[:entry['file_size']])
        print(f'  Current file: {len(old_data)} bytes, starts with {old_data[:8].hex()}')

        # Check capacity
        needed_clusters = (len(new_data) + fatx_cs - 1) // fatx_cs
        if needed_clusters > len(chain):
            print(f'ERROR: new file needs {needed_clusters} clusters but chain has {len(chain)}')
            sys.exit(1)

        if args.dry_run:
            print('\n[DRY RUN] Would write new data and update directory entry')
            return

        # Write new data to cluster chain
        padded = bytearray(new_data)
        # Pad last cluster with zeros
        pad_len = needed_clusters * fatx_cs - len(padded)
        if pad_len > 0:
            padded.extend(b'\x00' * pad_len)

        for i, c in enumerate(chain[:needed_clusters]):
            cv = cluster_to_virt(DATA_VIRT, c, fatx_cs)
            chunk = padded[i * fatx_cs: (i + 1) * fatx_cs]
            write_virtual(f, qhdr, l1, cv, chunk)

        # If new file uses fewer clusters, mark excess as free and fix chain end
        if needed_clusters < len(chain):
            # Set end-of-chain on last used cluster
            end_val = FAT_ENTRY_END_16 if fat_bits == 16 else FAT_ENTRY_END_32
            free_val = FAT_ENTRY_FREE_16 if fat_bits == 16 else FAT_ENTRY_FREE_32
            write_fat_entry(f, qhdr, l1, FAT_VIRT, chain[needed_clusters - 1], end_val, fat_bits)
            # Free excess clusters
            for c in chain[needed_clusters:]:
                write_fat_entry(f, qhdr, l1, FAT_VIRT, c, free_val, fat_bits)
                # Zero out the freed cluster data
                cv = cluster_to_virt(DATA_VIRT, c, fatx_cs)
                write_virtual(f, qhdr, l1, cv, b'\x00' * fatx_cs)
            print(f'  Released {len(chain) - needed_clusters} excess clusters')

        # Update file_size in directory entry
        dir_entry_virt = entry['virt_offset']
        size_bytes = struct.pack('<I', len(new_data))
        write_virtual(f, qhdr, l1, dir_entry_virt + 0x30, size_bytes)

        # Verify
        f.flush()
        L2_CACHE.clear()
        verify = bytearray()
        for c in chain[:needed_clusters]:
            cv = cluster_to_virt(DATA_VIRT, c, fatx_cs)
            verify.extend(read_virtual(f, qhdr, l1, cv, fatx_cs))
        verify = bytes(verify[:len(new_data)])
        if verify == new_data:
            print(f'\nSUCCESS: {fpath} updated ({entry["file_size"]} -> {len(new_data)} bytes)')
        else:
            print(f'\nWARNING: verification mismatch!')
            for i in range(min(len(verify), len(new_data))):
                if verify[i] != new_data[i]:
                    print(f'  First diff at byte {i}: got 0x{verify[i]:02X}, expected 0x{new_data[i]:02X}')
                    break


if __name__ == '__main__':
    main()
