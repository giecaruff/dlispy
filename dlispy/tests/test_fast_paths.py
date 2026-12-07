from io import BytesIO
from os import path
from struct import pack

import numpy as np
import pytest

from ..RCReader import (RC_RAW_DTYPE, readByRC, readByRC_vectorized, readCSINGL, readFSHORT, readISINGL,
                        readVSINGL)
from ..LogicalRecordSegment import parse_lr_segment, parseLRSegment
from ..Component import AbsentAttribute
from ..LogicalRecord import parseAttrInObjWithoutRef
from ..core import parse

DATA = path.join(path.dirname(path.dirname(path.dirname(path.realpath(__file__)))), 'data')
COMPOSITE = path.join(DATA, 'volve_data', 'WLC_PETROPHYSICAL_COMPOSITE_1.DLIS')
RAW_PROD = path.join(DATA, 'volve_data', 'WL_RAW_PROD_AAC-AIMG-CCL-GR_2016-08-18_2.DLIS')


def _bits(s):
    s = s.replace(' ', '')
    return int(s, 2).to_bytes(len(s) // 8, byteorder='big')


@pytest.mark.parametrize('reader, positive, negative', [
    # RP66 V1 Appendix B examples for 153 and -153
    (readFSHORT, '0100110010001000', '1011001110001000'),
    (readISINGL, '01000010 10011001 00000000 00000000', '11000010 10011001 00000000 00000000'),
    (readVSINGL, '00011001 01000100 00000000 00000000', '00011001 11000100 00000000 00000000'),
])
def test_non_ieee_floats(reader, positive, negative):
    assert reader(BytesIO(_bits(positive))) == 153.0
    assert reader(BytesIO(_bits(negative))) == -153.0


def test_csingl():
    assert readCSINGL(BytesIO(pack('>ff', 1.5, -2.0))) == complex(1.5, -2.0)


@pytest.mark.parametrize('code', sorted(RC_RAW_DTYPE))
def test_vectorized_matches_scalar(code):
    count = 2000
    raw = np.random.default_rng(code).integers(0, 256, RC_RAW_DTYPE[code].itemsize * count, dtype=np.uint8).tobytes()
    vectorized = readByRC_vectorized(code, BytesIO(raw), count).tolist()
    stream = BytesIO(raw)
    scalar = [readByRC(code, stream) for _ in range(count)]
    for v, s in zip(vectorized, scalar):
        assert v == s or (v != v and s != s)   # NaN == NaN


def test_segment_with_full_trailer():
    body = b'ABCDEFGH'
    # EFLR + checksum + trailing length + padding, 2 pad bytes (last one is the pad count)
    attrs = 0x80 | 0x04 | 0x02 | 0x01
    seg_len = 4 + len(body) + 2 + 2 + 2
    raw = pack('>HBB', seg_len, attrs, 3) + body + b'\x00\x02' + pack('>H', 0xBEEF) + pack('>H', seg_len)

    seg = parse_lr_segment(raw, 0)
    assert seg.readBody(None) == body
    assert seg.dataLen == len(body) and seg.trailerLen == 6 and seg._checksum == 0xBEEF
    assert seg.endPos == len(raw)
    assert seg.isEFLR and seg.hasChecksum and seg.hasTrailingLength and seg.hasPadding and not seg.hasSucc

    # Stream based (backward compatible) parser, segment not at the start of the stream.
    stream = BytesIO(b'xx' + raw)
    stream.seek(2)
    seg = parseLRSegment(stream)
    assert stream.tell() == len(raw) + 2 and seg.startPos == 2 and seg.readBody(None) == body


def test_absent_attribute_without_template():
    attr = parseAttrInObjWithoutRef(BytesIO(bytes([0x00])))
    assert type(attr) is AbsentAttribute and attr.value is None


def test_lazy_load_multiple_logical_files():
    """Each logical file must keep its own IFLR segments (they used to share, and lose, the same list)."""
    _, eager = parse(COMPOSITE)
    _, lazy = parse(COMPOSITE, eflr_only=True)
    assert len(lazy) == 2
    with open(COMPOSITE, 'rb') as fs:
        for lf in lazy:
            assert len(lf.frameDataDict) == 0
            lf.loadIFLR(fs)
    for e, l in zip(eager, lazy):
        assert list(e.frameArrays) == list(l.frameArrays)
        for name in e.frameArrays:
            a, b = e.frameArrays[name], l.frameArrays[name]
            np.testing.assert_array_equal(a.frameNumbers, b.frameNumbers)
            for x, y in zip(a.values, b.values):
                np.testing.assert_array_equal(x, y)


def test_frame_arrays_match_frame_data():
    _, lfs = parse(RAW_PROD)
    lf = lfs[0]
    assert lf.frameArrays
    for name, fa in lf.frameArrays.items():
        fds = lf.frameDataDict[name]
        assert len(fa) == len(fds)
        assert fa.frameNumbers.tolist() == [fd.frameNumber for fd in fds]
        for i, column in enumerate(fa.values):
            assert column.dtype.isnative
            np.testing.assert_array_equal(column, np.array([fd.slots[i] for fd in fds]))   # NaN == NaN
    image = lf.frameArrays[next(n for n in lf.frameArrays if n.identifier == '30B')]
    assert image.values[5].shape == (1388, 1536)
    assert image[image.channels[5].ObName.identifier] is image.values[5]
