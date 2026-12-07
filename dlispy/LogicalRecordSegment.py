import io
import mmap
from struct import Struct

from .common import myLogger, readBytes

logger = myLogger("LogicalRecordSegment")


# Bit masks of the Logical Record Segment attributes byte (RP66 V1, section 2.2.2.1).
ATTR_EFLR = 0x80
ATTR_PREDECESSOR = 0x40
ATTR_SUCCESSOR = 0x20
ATTR_ENCRYPTED = 0x10
ATTR_ENCRYPTION_PACKET = 0x08
ATTR_CHECKSUM = 0x04
ATTR_TRAILING_LENGTH = 0x02
ATTR_PADDING = 0x01

_S_HEADER = Struct('>HBB')     # segment length (UNORM), attributes (USHORT), logical record type (USHORT)
_S_UNORM = Struct('>H')

LAZY_LOAD = True


def read_range(source, start, length):
    """
    Read ``length`` bytes starting at absolute position ``start`` of ``source``.

    ``source`` may be an in-memory buffer (bytes, bytearray, memoryview, mmap) or a seekable binary file object.
    """
    if isinstance(source, (bytes, bytearray, memoryview, mmap.mmap)):
        data = source[start:start + length]
        if len(data) != length:
            raise Exception('Can not read {} bytes only {} left'.format(length, len(data)))
        return bytes(data)
    source.seek(start, io.SEEK_SET)
    return readBytes(source, length)


class LogicalRecordSegment(object):
    """
    Represent Logical Record Segment.
    """
    __slots__ = ('_startPos', '_segLen', '_attrs', '_lrType', '_encryptPkt', '_dataLen', '_padCount',
                 '_checksum', '_trailerLen', '_body', '_dataStartPos')

    def __init__(self):
        self._startPos = 0
        self._segLen = 0
        # Attributes byte, see the ATTR_* masks.
        self._attrs = 0
        # Type of Logical record (version 1 only). Otherwise reserved bits in v2.
        self._lrType = None
        # An EncryptionPacket
        self._encryptPkt = None
        # Length of the available data (the body) in this segment.
        self._dataLen = 0
        # Optional fields in the trailer
        self._padCount = 0
        self._checksum = None
        self._trailerLen = 0
        self._body = None
        self._dataStartPos = 0

    def __str__(self):
        return 'LogicalRecordSegment[len:{} isEFLR:{} hasPredecessor:{} hasSuccessor:{} encrypted:{} ' \
               'hasEncryptPkt:{} hasCheckSum:{} hasTrailLen:{} hasPad:{} lrType:{}]'.format(
            self._segLen,
            self.isEFLR,
            self.hasPred,
            self.hasSucc,
            self.encrypted,
            self.hasEncryptionPkt,
            self.hasChecksum,
            self.hasTrailingLength,
            self.hasPadding,
            self.lrType)

    @property
    def startPos(self):
        return self._startPos

    @property
    def endPos(self):
        return self._startPos + self._segLen

    @property
    def segLen(self):
        return self._segLen

    @property
    def isEFLR(self):
        return bool(self._attrs & ATTR_EFLR)

    @property
    def hasPred(self):
        """True if the segment has a predecessor segment."""
        return bool(self._attrs & ATTR_PREDECESSOR)

    @property
    def hasSucc(self):
        """True if the segment has a successor segment."""
        return bool(self._attrs & ATTR_SUCCESSOR)

    @property
    def encrypted(self):
        return bool(self._attrs & ATTR_ENCRYPTED)

    @property
    def hasEncryptionPkt(self):
        return bool(self._attrs & ATTR_ENCRYPTION_PACKET)

    @property
    def hasChecksum(self):
        return bool(self._attrs & ATTR_CHECKSUM)

    @property
    def hasTrailingLength(self):
        return bool(self._attrs & ATTR_TRAILING_LENGTH)

    @property
    def hasPadding(self):
        return bool(self._attrs & ATTR_PADDING)

    @property
    def hasTrailer(self):
        return bool(self._attrs & (ATTR_PADDING | ATTR_CHECKSUM | ATTR_TRAILING_LENGTH))

    @property
    def dataStartPos(self):
        """Absolute position of the body of this segment in the DLIS file."""
        return self._dataStartPos

    @property
    def dataLen(self):
        """Length of the body of this segment (without encryption packet and trailer)."""
        return self._dataLen

    def readBody(self, source):
        """
        Return the body of this segment. EFLR bodies are loaded while parsing, IFLR bodies are read on demand from
        ``source`` (the DLIS file object or an in-memory buffer of the whole file).
        """
        if self._body is not None:
            return self._body
        return read_range(source, self._dataStartPos, self._dataLen)

    @property
    def lrType(self):
        return self._lrType

    @property
    def trailerLen(self):
        return self._trailerLen


def parse_lr_segment(buf, pos):
    """
    Parse a Logical Record Segment starting at ``pos`` of the in-memory buffer ``buf`` (bytes or mmap).

    The body of EFLR segments is copied, IFLR segments only record the position of their body (lazy loading).

    :return: The logical record segment object. Its ``endPos`` is the position of the next segment.
    """
    lrSeg = LogicalRecordSegment()
    lrSeg._startPos = pos
    segLen, attrs, lrType = _S_HEADER.unpack_from(buf, pos)
    if segLen % 2 != 0 or segLen < 16:
        raise Exception('Illegal Logical Record Segment length {} at position {}'.format(segLen, pos))
    end = pos + segLen
    if end > len(buf):
        raise Exception('Logical Record Segment at position {} exceeds the end of file'.format(pos))
    lrSeg._segLen = segLen
    lrSeg._attrs = attrs
    lrSeg._lrType = lrType

    # Trailer: [padding (pad count is the last pad byte)] [checksum UNORM] [trailing length UNORM]
    trailerEnd = end
    if attrs & ATTR_TRAILING_LENGTH:
        trailerEnd -= 2
        trailingLength = _S_UNORM.unpack_from(buf, trailerEnd)[0]
        if trailingLength != segLen:
            raise Exception('Trailing length {} does not match segment length {} at position {}'
                            .format(trailingLength, segLen, pos))
    if attrs & ATTR_CHECKSUM:
        trailerEnd -= 2
        lrSeg._checksum = _S_UNORM.unpack_from(buf, trailerEnd)[0]
    if attrs & ATTR_PADDING:
        lrSeg._padCount = buf[trailerEnd - 1]
        trailerEnd -= lrSeg._padCount
    lrSeg._trailerLen = end - trailerEnd

    # Body, possibly preceded by an encryption packet.
    dataStart = pos + 4
    if attrs & ATTR_ENCRYPTION_PACKET:
        lrSeg._encryptPkt = EncryptionPacket.from_buffer(buf, dataStart)
        dataStart += len(lrSeg._encryptPkt)
    lrSeg._dataStartPos = dataStart
    lrSeg._dataLen = trailerEnd - dataStart
    if lrSeg._dataLen < 0 and not (attrs & ATTR_ENCRYPTED):
        raise Exception('Illegal negative data length of {:d}'.format(lrSeg._dataLen))

    # Eagerly load the body of non encrypted EFLR, IFLRs are loaded lazily.
    if (attrs & ATTR_EFLR) and not (attrs & ATTR_ENCRYPTED):
        lrSeg._body = bytes(buf[dataStart:trailerEnd])
    return lrSeg


def parseLRSegment(fs):
    """
    Parse a Logical Record Segment from a file stream positioned at its start. After the call the stream is
    positioned at the end of the segment.

    Kept for backward compatibility, :func:`parse_lr_segment` on an in-memory buffer is much faster.

    :param fs: The file stream
    :return: The logical record segment object
    """
    start = fs.tell()
    segLen = _S_UNORM.unpack(readBytes(fs, 2))[0]
    fs.seek(start, io.SEEK_SET)
    buf = readBytes(fs, segLen)
    lrSeg = parse_lr_segment(buf, 0)
    # Translate the positions from the local buffer to the file.
    lrSeg._startPos += start
    lrSeg._dataStartPos += start
    return lrSeg


class EncryptionPacket(object):
    """
    Represent EncryptionPacket in LogicalRecordSegment.
    """

    # Rep code UNORM
    length = None
    # This is the organization code of the group responsible for the computer
    # program that encrypted the record (see Appendix A). This field is required.
    # Rep code UNORM
    prodCode = None
    payload = None
    LENGTH_UNORM = 2

    def __len__(self):
        return self.length

    def __init__(self, fs=None):
        if fs is not None:
            self.length = _S_UNORM.unpack(readBytes(fs, 2))[0]
            self.prodCode = _S_UNORM.unpack(readBytes(fs, 2))[0]
            self.payload = readBytes(fs, self._payload_len())

    def _payload_len(self):
        payLen = self.length - self.LENGTH_UNORM - self.LENGTH_UNORM
        if payLen < 0:
            raise Exception('Negative encryption payload of {:d}'.format(payLen))
        return payLen

    @classmethod
    def from_buffer(cls, buf, pos):
        pkt = cls()
        pkt.length, pkt.prodCode = Struct('>HH').unpack_from(buf, pos)
        start = pos + 4
        pkt.payload = bytes(buf[start:start + pkt._payload_len()])
        return pkt
