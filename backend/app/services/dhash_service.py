from collections import defaultdict
from datetime import timedelta
from typing import List, Dict, Any, Optional, Tuple
from PIL import Image
import numpy as np
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.core.path_security import chunked
from app.models.entities import Media, File, Thumbnail

_INACTIVE_FILE_STATUSES = ("missing", "trashed")


def compute_dhash(img: Image.Image) -> str:
    """Computes a 64-bit Difference Hash (dHash) formatted as a 16-character hex string."""
    gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(gray.get_flattened_data()) if hasattr(gray, "get_flattened_data") else list(gray.getdata())

    decimal_val = 0
    bit_idx = 0
    for row in range(8):
        row_offset = row * 9
        for col in range(8):
            pixel_left = pixels[row_offset + col]
            pixel_right = pixels[row_offset + col + 1]
            if pixel_left > pixel_right:
                decimal_val |= 1 << (63 - bit_idx)
            bit_idx += 1

    return f"{decimal_val:016x}"


def hamming_distance(h1: str, h2: str) -> int:
    """Calculates the bitwise Hamming distance between two 16-hex dHash strings."""
    try:
        return (int(h1, 16) ^ int(h2, 16)).bit_count()
    except Exception:
        return 64


def _build_band_index(hashes: List[int], num_bands: int) -> List[Dict[int, List[int]]]:
    """
    Splits 64-bit hashes into `num_bands` disjoint chunks.
    By the pigeonhole principle, any pair with Hamming distance < num_bands
    shares an exact match in at least one band (100% recall, zero false negatives).
    """
    band_bits = 64 // num_bands
    mask = (1 << band_bits) - 1
    buckets: List[Dict[int, List[int]]] = [defaultdict(list) for _ in range(num_bands)]
    for idx, h in enumerate(hashes):
        for b in range(num_bands):
            key = (h >> (b * band_bits)) & mask
            buckets[b][key].append(idx)
    return buckets


def _candidate_indices_from_bands(
    h: int,
    num_bands: int,
    buckets: List[Dict[int, List[int]]],
    self_idx: int,
) -> set:
    band_bits = 64 // num_bands
    mask = (1 << band_bits) - 1
    cands = set()
    for b in range(num_bands):
        key = (h >> (b * band_bits)) & mask
        cands.update(buckets[b].get(key, ()))
    cands.discard(self_idx)
    return cands


def _format_media_entry(m: Any, dist: int) -> Dict[str, Any]:
    similarity_pct = round((64 - dist) / 64.0 * 100, 1)
    return {
        "id": m.id,
        "media_id": m.id,
        "filename": m.primary_filename,
        "size_bytes": m.primary_size,
        "captured_at": m.captured_at.isoformat() if m.captured_at else None,
        "dhash": m.dhash,
        "distance": dist,
        "similarity_pct": similarity_pct,
    }


def find_similar_media_groups(
    db: Session,
    user_id: str,
    max_distance: int = 6,
    max_time_diff_hours: Optional[int] = None,
    limit: int = 100
) -> List[Dict[str, Any]]:
    """
    Finds clusters of visually similar active photos (e.g. burst shots, slight edits)
    that have different canonical SHA-256 hashes and Hamming distance <= max_distance.
    Uses exact pigeonhole banding (4x16-bit for d<=3, 8x8-bit for d<=7) for fast global
    lookup with 100% recall, and O(N log N) sliding window when time constraint is active.
    """
    media_list = (
        db.query(
            Media.id,
            Media.canonical_sha256,
            Media.dhash,
            Media.captured_at,
            Media.width,
            Media.height,
            Media.media_type,
            func.min(File.filename).label("primary_filename"),
            func.max(File.size_bytes).label("primary_size"),
            func.count(File.id).label("copies_count")
        )
        .join(File, Media.id == File.media_id)
        .filter(
            Media.user_id == user_id,
            Media.dhash.isnot(None),
            Media.media_type == "image",
            File.availability_status.notin_(_INACTIVE_FILE_STATUSES),
        )
        .group_by(Media.id)
        .all()
    )

    if not media_list:
        return []

    valid_items: List[Tuple[Any, int]] = []
    for m in media_list:
        try:
            valid_items.append((m, int(m.dhash, 16)))
        except (ValueError, TypeError):
            continue

    if not valid_items:
        return []

    clusters: List[Dict[str, Any]] = []

    # CASE A: Temporal window active (burst shots / same day) -> sliding window
    if max_time_diff_hours is not None:
        window_delta = timedelta(hours=max_time_diff_hours)
        dated_items = [item for item in valid_items if item[0].captured_at is not None]
        dated_items.sort(key=lambda x: x[0].captured_at)

        visited = set()
        for i in range(len(dated_items)):
            if len(clusters) >= limit:
                break
            m1, dhash1_int = dated_items[i]
            if m1.id in visited:
                continue

            similar_items = []
            for j in range(i + 1, len(dated_items)):
                m2, dhash2_int = dated_items[j]
                if m2.captured_at - m1.captured_at > window_delta:
                    break
                if m2.id in visited or m1.canonical_sha256 == m2.canonical_sha256:
                    continue

                dist = (dhash1_int ^ dhash2_int).bit_count()
                if dist <= max_distance:
                    similar_items.append(_format_media_entry(m2, dist))
                    visited.add(m2.id)

            if similar_items:
                visited.add(m1.id)
                base_dict = _format_media_entry(m1, 0)
                media_items = [base_dict] + similar_items
                clusters.append({
                    "group_id": f"sim_{m1.id}",
                    "base_media": base_dict,
                    "similar_count": len(media_items),
                    "count": len(media_items),
                    "matches": similar_items,
                    "media_items": media_items,
                })
    # CASE B: Global search with exact pigeonhole banding (100% recall for max_distance <= 7)
    elif max_distance <= 7:
        num_bands = 4 if max_distance <= 3 else 8
        hashes = [item[1] for item in valid_items]
        buckets = _build_band_index(hashes, num_bands)
        visited = set()

        for i, (m1, q_val) in enumerate(valid_items):
            if len(clusters) >= limit:
                break
            if i in visited:
                continue

            q_sha = m1.canonical_sha256
            candidates = _candidate_indices_from_bands(q_val, num_bands, buckets, i)
            matched: List[Tuple[int, int]] = []
            for idx in candidates:
                if idx in visited:
                    continue
                m2, h2 = valid_items[idx]
                if m2.canonical_sha256 == q_sha:
                    continue
                dist = (q_val ^ h2).bit_count()
                if dist <= max_distance:
                    matched.append((idx, dist))

            if matched:
                matched.sort(key=lambda x: x[1])
                visited.add(i)
                similar_items = []
                for idx, dist in matched:
                    visited.add(idx)
                    similar_items.append(_format_media_entry(valid_items[idx][0], dist))

                base_dict = _format_media_entry(m1, 0)
                media_items = [base_dict] + similar_items
                clusters.append({
                    "group_id": f"sim_{m1.id}",
                    "base_media": base_dict,
                    "similar_count": len(media_items),
                    "count": len(media_items),
                    "matches": similar_items,
                    "media_items": media_items,
                })
    # CASE C: Wide threshold (max_distance > 7) -> vectorized NumPy SIMD popcount fallback
    else:
        arr_hashes = np.array([item[1] for item in valid_items], dtype=np.uint64)
        shas = [item[0].canonical_sha256 for item in valid_items]
        n = len(arr_hashes)
        visited_mask = np.zeros(n, dtype=bool)

        for i in range(n):
            if len(clusters) >= limit:
                break
            if visited_mask[i]:
                continue

            q_val = arr_hashes[i]
            q_sha = shas[i]
            m1 = valid_items[i][0]

            dist_arr = np.bitwise_count(arr_hashes ^ q_val)
            cand_indices = np.where((~visited_mask) & (dist_arr <= max_distance))[0]
            matched = [(int(idx), int(dist_arr[idx])) for idx in cand_indices if idx != i and shas[int(idx)] != q_sha]

            if matched:
                visited_mask[i] = True
                similar_items = []
                for idx, dist in matched:
                    visited_mask[idx] = True
                    similar_items.append(_format_media_entry(valid_items[idx][0], dist))

                base_dict = _format_media_entry(m1, 0)
                media_items = [base_dict] + similar_items
                clusters.append({
                    "group_id": f"sim_{m1.id}",
                    "base_media": base_dict,
                    "similar_count": len(media_items),
                    "count": len(media_items),
                    "matches": similar_items,
                    "media_items": media_items,
                })

    # Batch annotate has_thumbnail (chunked for SQLite bind limit)
    all_cluster_media_ids = list({
        item["id"]
        for c in clusters
        for item in c["media_items"]
    })
    if all_cluster_media_ids:
        has_thumb_set = set()
        for id_chunk in chunked(all_cluster_media_ids, 900):
            for (mid,) in db.query(Thumbnail.media_id).filter(Thumbnail.media_id.in_(id_chunk)).all():
                has_thumb_set.add(mid)
        for c in clusters:
            c["base_media"]["has_thumbnail"] = c["base_media"]["id"] in has_thumb_set
            for m in c["matches"]:
                m["has_thumbnail"] = m["id"] in has_thumb_set
            for item in c["media_items"]:
                item["has_thumbnail"] = item["id"] in has_thumb_set

    return clusters
