from struct import Struct

from .common import myLogger, DLIS_VERSION, readBytes
from .LogicalRecordSegment import parse_lr_segment

logger = myLogger("VisibleRecord")

_S_VR_HEADER = Struct('>HBB')   # length (UNORM), 0xFF, format version (USHORT)


class VisibleRecord(object):
    """
    Visible Record consists of three parts in order:

    - Visible Record Length expressed in Representation Code UNORM

    - Two-byte Format version field

    - One or more complete Logical Record Segments

    """

    # Header attributes
    VERSION_FIXED_VALUE = 0xFF
    HEADER_LENGTH = _S_VR_HEADER.size

    __slots__ = ('_len', '_ff', '_version', '_startPos', '_restPos', '_lrSegList')

    def __init__(self):
        self._len = None
        self._ff = None
        self._version = None
        self._startPos = 0
        self._restPos = 0
        self._lrSegList = []

    def __str__(self):
        return '\nVisibleRecord[Length={} Version={} startPos={}, remaining={}]'.format(
            self._len,
            self._version,
            self._startPos,
            self.remaining
        )

    @property
    def remaining(self):
        return self._len - self._restPos

    @property
    def lrSegList(self):
        return self._lrSegList

    @property
    def endPos(self):
        return self._startPos + self._len

    @staticmethod
    def parse_buffer(buf, pos):
        """
        Parse the Visible Record starting at ``pos`` of the in-memory buffer ``buf`` (bytes or mmap), including all
        its Logical Record Segments.
        """
        vr = VisibleRecord()
        vr._startPos = pos
        vr._len, vr._ff, vr._version = _S_VR_HEADER.unpack_from(buf, pos)
        if vr._ff != VisibleRecord.VERSION_FIXED_VALUE:
            raise Exception('VisibleRecord, expected 0xFF at position {} but get {:#x}'.format(pos + 2, vr._ff))
        if vr._version != DLIS_VERSION:
            raise Exception(
                'VisibleRecord, unsupported format version. Expected {}, but get {}, at file position {}'
                    .format(DLIS_VERSION, vr._version, pos))

        end = pos + vr._len
        segPos = pos + VisibleRecord.HEADER_LENGTH
        while segPos < end:
            seg = parse_lr_segment(buf, segPos)
            vr._lrSegList.append(seg)
            segPos = seg.endPos
        if segPos != end:
            raise Exception('Logical Record Segments overrun the Visible Record starting at position {}'.format(pos))
        vr._restPos = vr._len
        return vr

    @staticmethod
    def parse(fs):
        """
        Parse a Visible Record from a file stream positioned at its start. After the call the stream is positioned at
        the end of the visible record. Kept for backward compatibility, :meth:`parse_buffer` is faster.
        """
        start = fs.tell()
        header = readBytes(fs, VisibleRecord.HEADER_LENGTH)
        length = _S_VR_HEADER.unpack(header)[0]
        buf = header + readBytes(fs, length - VisibleRecord.HEADER_LENGTH)
        vr = VisibleRecord.parse_buffer(buf, 0)
        # Translate the positions from the local buffer to the file.
        vr._startPos = start
        for seg in vr._lrSegList:
            seg._startPos += start
            seg._dataStartPos += start
        return vr
