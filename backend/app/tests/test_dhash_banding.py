import random
from app.services.dhash_service import _build_band_index, _candidate_indices_from_bands


def test_dhash_banding_100_percent_recall():
    rng = random.Random(42)
    base_hashes = [rng.getrandbits(64) for _ in range(150)]
    # Inject near-duplicates with exact Hamming distances 1..7 from base[0..6]
    hashes = list(base_hashes)
    for d in range(1, 8):
        target = base_hashes[d]
        mask = 0
        for bit in rng.sample(range(64), d):
            mask |= 1 << bit
        hashes.append(target ^ mask)

    for max_d, num_bands in [(3, 4), (6, 8), (7, 8)]:
        buckets = _build_band_index(hashes, num_bands)
        for i, h in enumerate(hashes):
            cands = _candidate_indices_from_bands(h, num_bands, buckets, i)
            expected = {
                j for j, h2 in enumerate(hashes)
                if j != i and (h ^ h2).bit_count() <= max_d
            }
            assert expected.issubset(cands), f"Missing recall at max_d={max_d} for index {i}"
