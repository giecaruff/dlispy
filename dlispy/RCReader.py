import datetime
import math
from enum import Enum
from .common import JsonAble, readBytes
from struct import Struct
import numpy as np


# RP66 V1 Representation code use big-endian.

def _read_struct(stream, _struct):
    """
    Read a struct from a given stream.
    """
    b = stream.read(_struct.size)
    if len(b) != _struct.size:
        raise Exception('Can not read {} bytes only {} left'.format(_struct.size, len(b)))
    return _struct.unpack(b)


def _fshort_from_raw(v):
    """Decode a raw 16-bit FSHORT: 12-bit two's complement fractional mantissa (sign + 11 bits) and 4-bit exponent."""
    m = v >> 4
    if m & 0x800:
        m -= 0x1000
    return math.ldexp(float(m), (v & 0xF) - 11)


def _isingl_from_raw(v):
    """Decode a raw 32-bit IBM System/360 single precision float."""
    value = math.ldexp(float(v & 0x00FFFFFF), 4 * (((v >> 24) & 0x7F) - 64) - 24)
    return -value if v & 0x80000000 else value


def _vax_swap(v):
    """VAX stores the two 16-bit words of a float little-endian; reorder the raw big-endian word into S|E|F."""
    return ((v & 0xFF00FF00) >> 8) | ((v & 0x00FF00FF) << 8)


def _vsingl_from_raw(v):
    """Decode a raw 32-bit VAX F floating point value (as read big-endian from the file)."""
    v = _vax_swap(v)
    exp = (v >> 23) & 0xFF
    if exp == 0:
        return 0.0
    value = math.ldexp(float((v & 0x7FFFFF) | 0x800000), exp - 152)
    return -value if v & 0x80000000 else value


S_FSHORT = Struct('>H')

def readFSHORT(stream):
    """
    Read FSHORT (low precision floating point)

    :type stream: FileIO or ByteIO
    :param stream: the stream object, could be either FileIO or ByteIO

    :return: The result
    :rtype: float
    """
    return _fshort_from_raw(_read_struct(stream, S_FSHORT)[0])


S_FSINGL = Struct('>f')
def readFSINGL(stream):
    """
    read FSINGL from stream

    :type stream: FileIO or ByteIO
    :param stream: The stream to read

    :return: the result.
    :rtype: float
    """
    return _read_struct(stream, S_FSINGL)[0]


S_FSING1 = Struct('>ff')
class FSING1(JsonAble):
    """
    FSING1, Validated Single Precision Floating Point with confidence interval of [value - bound, value + bound]
    """
    def __init__(self, theStream):
        """Constructor from a stream."""
        self.value, self.bound = S_FSING1.unpack(theStream.read(S_FSING1.size))

    def __eq__(self, other):
        return self.value == other.value and self.bound == other.bound


#TODO: untested
def readFSING1(stream):
    """
    Read FSING1.

    :type stream: FileIO or ByteIO
    :param stream: The stream object to read from.


    :return: The value.
    :rtype: FSING1
    """
    # raise Exception("FSING1 not supported")
    return FSING1(stream)


S_FSING2 = Struct('>fff')
class FSING2(JsonAble):
    """
    Two-Way Validated Single Precision Floating Point with a confidence interval of
    [V - A, V + B].
    """
    def __init__(self, stream):
        self.V, self.A, self.B = S_FSING2.unpack(stream.read(S_FSING2.size))


    def __eq__(self, other):
        return self.V == other.V \
               and self.A == other.A \
               and self.B == other.B

    def toJSON(self):
        return dict(V=self.V, A=self.A, B=self.B)


#TODO: untested
def readFSING2(stream):
    """
    Read FSING2 from stream

    :type stream: FileIO or ByteIO
    :param stream: stream to be read

    :return: the result
    :rtype: FSING2
    """
    # raise Exception("FSING2 not supported")
    return FSING2(stream)


S_RAW32 = Struct('>I')

def readISINGL(stream):
    """
    Read ISINGL (IBM single precision floating point) from stream

    :type stream: FileIO or ByteIO
    :param stream: stream to be read

    :return: the result
    :rtype: float

    """
    return _isingl_from_raw(_read_struct(stream, S_RAW32)[0])


def readVSINGL(stream):
    """
    Read VSINGL (VAX single precision floating point) from given stream

    :type stream: FileIO or ByteIO
    :param stream: stream to be read

    :return: result
    :rtype: float

    """
    return _vsingl_from_raw(_read_struct(stream, S_RAW32)[0])


S_FDOUBL = Struct('>d')
def readFDOUBL(stream):
    """
    Read FDOUBL from given stream

    :type stream: FileIO or ByteIO
    :param stream: stream to be read

    :return: Result.
    :rtype: float
    """
    return _read_struct(stream, S_FDOUBL)[0]



S_FDOUB1 =  Struct('>dd')
class FDOUB1(JsonAble):

    """
    Validated Double Precision Floating Point with a confidence interval of [V - A, V + A].
    """

    def __init__(self, stream):
        """
        Constructor a FDOUB1 from a stream.
        :type stream: FileIO or ByteIO
        :param stream: stream to be read
        """

        self.V, self.A = S_FDOUB1.unpack(stream.read(S_FDOUB1.size))

    def __eq__(self, other):
        return self.V == other.V and self.A == other.A

    def toJSON(self):
        return dict(V=self.V, A=self.A)

def readFDOUB1(stream):
    """
    Read FDOUB1 from given stream
    :type stream: FileIO or ByteIO
    :param stream: stream to be read

    :return: Result.
    :rtype: FDOUB1
    """
    return FDOUB1(stream)


S_FDOUB2 = Struct('>ddd')
class FDOUB2(JsonAble):
    """
    Two-Way Validated Double Precision Floating Point with a confidence interval of [V - A, V + B].
    """
    def __init__(self, stream):
        """Constructor from a stream."""
        self.V, self.A, self.B = S_FDOUB2.unpack(stream.read(S_FDOUB2.size))

    def __eq__(self, other):
        return self.V == other.V \
               and self.A == other.A \
               and self.B == other.B

    def toJSON(self):
        return dict(V=self.V, A=self.A, B=self.B)


def readFDOUB2(stream):
    """
    Read FDOUB2 from given stream

    :type stream: FileIO or ByteIO
    :param stream: Where to read

    :return: Result
    :rtype: FDOUB2
    """

    return FDOUB2(stream)


S_CSINGL = Struct('>ff')
def readCSINGL(stream):
    """
    Read Single Precision Complex.

    :type stream: FileIO or ByteIO
    :param stream: The Stream.

    :return: result
    :rtype: complex

    """
    return complex(*_read_struct(stream, S_CSINGL))


S_CDOUBL = Struct('>dd')
def readCDOUBL(stream):
    """
    Read Double Precision Complex from stream

    :type stream: FileIO or ByteIO
    :param stream: Where to read from

    :return: result
    :rtype: complex
    """
    return complex(*_read_struct(stream, S_CDOUBL))


S_SSHORT = Struct('>b')
def readSSHORT(stream):
    """
    Read short signed integer

    :type stream: FileIO or ByteIO
    :param stream: Where to read from

    :return: result
    :rtype: int     
    """
    return _read_struct(stream, S_SSHORT)[0]


S_SNORM = Struct('>h')
def readSNORM(stream):
    """
    Read Normal Signed Integer
    
    :type stream: FileIO or ByteIO
    :param stream: Where to read from

    :return: result
    :rtype: int
    """
    return _read_struct(stream, S_SNORM)[0]


S_SLONG =  Struct('>i')
def readSLONG(stream):
    return _read_struct(stream, S_SLONG)[0]

S_USHORT =   Struct('>B')
def readUSHORT(stream):
    """
    read short unsigned integer from given stream

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: int
    """
    return _read_struct(stream, S_USHORT)[0]

S_UNORM = Struct('>H')
def readUNORM(stream):
    """
    read Normal Unsigned Integer from given stream

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: int
    """
    return _read_struct(stream, S_UNORM)[0]

S_ULONG = Struct('>I')
def readULONG(stream):
    """
    read Long Unsigned Integer from given stream

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: int
    """
    return _read_struct(stream, S_ULONG)[0]



def readUVARI(stream):
    """
    Reads a Variable-Length Unsigned Integer from stream

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: int

    """
    b = stream.read(1)[0]
    if b & 0x80:
        if b & 0x40:
            b &= 0x3F
            for i in range(3):
                b <<= 8
                b |= stream.read(1)[0]
        else:
            b &= 0x7F
            b <<= 8
            b |= stream.read(1)[0]
    return b


def readIDENT(stream):
    """
    Read a Variable-Length Identifier from given stream. Note: some of DLIS file vendor doesn't follow the standard,
    for example whitespace is included also some not of non ASCII char are included, so in case it failed to decode with
    ASCII, we will also try with CP1252.

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: str
    """
    l = stream.read(1)[0]
    payload = stream.read(l)
    try:
        return payload.decode('ascii')
    except UnicodeDecodeError:
        return payload.decode('cp1252')


def readASCII(stream):
    """
    Read ASCII.

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: str

    """
    l = readUVARI(stream)
    payload = stream.read(l)
    try:
        return payload.decode('ascii')
    except UnicodeDecodeError:
        # Some DLIS file contains some special char which is out of ASCII, try cp1252 instead.
        try:
            return payload.decode('cp1252')
        except UnicodeDecodeError:
            return payload.decode('iso-8859-1')



class TZ(Enum):
    """A enum class to define different type of timezone info in RP66, note: it is different from timezone in python"""
    LocalStandard = 0
    LocalDaylightSavings = 1
    GreenwichMeanTime = 2

    def toJSON(self):
        return {'timezone':self.name}


S_DTIME = Struct('>BBBBBBH')


class DTime(JsonAble):
    """
    Represent DTime object.
    Attributes:

        time  - time. The actual time info
        tzone - TZ. Time zone info.

    """
    YEAR_OFFSET = 1900

    def __init__(self, stream):
        y, tz_m, d, h, min, s, ms = S_DTIME.unpack(stream.read(S_DTIME.size))
        # Now fix various fields
        y += self.YEAR_OFFSET
        mon = tz_m & 0xF
        self.tzone = TZ(tz_m >> 4)
        self.time = datetime.datetime(y, mon, d, h, min, s, ms * 1000)

    def __str__(self):
        return "Dtime[time:{} timeZone:{}]".format(self.time,self.tzone)

    def toJSON(self):
        return dict(time=str(self.time), tzone=self.tzone)


def readDTIME(stream):
    """
    Read DTIME

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: DTime
    """

    return DTime(stream)


def readORIGIN(stream):

    """
    Reads a ORIGIN from stream which must have read(n) implemented that returns a single unsigned byte.
    """
    return readUVARI(stream)


class ObName(JsonAble):
    """
    Represent Object Name
    Attributes:

        origin - int
        copy - int
        identifier - str
    """

    def __init__(self, stream = None):
        if stream is not None:
            self.origin = readORIGIN(stream)
            self.copy = readUSHORT(stream)
            self.identifier = readIDENT(stream)

    def __eq__(self, other):
        return self.identifier == other.identifier and self.origin == other.origin and self.copy == other.copy

    def __hash__(self):
        return hash((self.identifier, self.origin, self.copy))

    def __str__(self):
        return "OBNAME[origin:{} copy:{} identifier:{}]".format(self.origin, self.copy, self.identifier)

    @staticmethod
    def instance(origin, copy, identifier):
        """
        Create a new ObName instance with given parameter

        :type origin: int

        :type copy: int

        :type identifier: str

        :return: A new instance.
        :rtype: ObName
        """
        newInstance = ObName()
        newInstance.origin = origin
        newInstance.copy = copy
        newInstance.identifier = identifier
        return newInstance


def readOBNAME(stream):
    """
    Read object name

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: ObName

    """
    return ObName(stream)


class ObjRef(JsonAble):
    """"
    Represent Object reference.
    Attributes:

        type - str
        origin - int.
        copy - int
        identifier - str

    """
    def __init__(self, stream):
        self.type = readIDENT(stream)
        self.origin = readORIGIN(stream)
        self.copy = readUVARI(stream)
        self.identifier = readIDENT(stream)


def readOBJREF(stream):
    """
    Read a Object reference.

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: ObjRef
    """
    return ObjRef(stream)


class ATTREF(JsonAble):
    """
    Represent Attribute reference object.

    Attributes:
        type - str.
        origin - int.
        copy - int.
        identifier - str.
        label - str.

    """
    def __init__(self, stream):
        """Constructor from a stream."""
        self.type = readIDENT(stream)
        self.origin = readORIGIN(stream)
        self.copy = readUVARI(stream)
        self.identifier = readIDENT(stream)
        self.label = readIDENT(stream)


#TODO: not tested with sample data
def readATTREF(stream):
    """
    Read Attribute Reference

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: ATTREF

    """
    return ATTREF(stream)

S_STATUS = Struct('>B')
def readSTATUS(stream):
    """
    Read Boolean Status Value from given stream, if return value == 1, it means "Value", "ALLOWED", "TRUE", "ON", if return value
    == 0, it means "DISALLOWED", "FALSE", or "OFF"

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: int
    """
    return _read_struct(stream, S_STATUS)[0]

def readUNITS(stream):
    """
    Read units from given stream

    :type stream: FileIO or BytesIO
    :param stream: Where to read from

    :return: result
    :rtype: str
    """
    return readASCII(stream)


CODE_TO_RC = {1:'FSHORT',
              2: 'FSINGL',
              3: 'FSING1',
              4: 'FSING2',
              5: 'ISINGL',
              6: 'VSINGL',
              7: 'FDOUBL',
              8: 'FDOUB1',
              9: 'FDOUB2',
              10: 'CSINGL',
              11: 'CDOUBL',
              12: 'SSHORT',
              13: 'SNORM',
             14: 'SLONG',
             15: 'USHORT',
             16: 'UNORM',
             17: 'ULONG',
             18: 'UVARI',
             19: 'IDENT',
             20: 'ASCII',
             21: 'DTIME',
             22: 'ORIGIN',
             23: 'OBNAME',
             24: 'OBJREF',
             25: 'ATTREF',
             26: 'STATUS',
             27: 'UNITS'}

RC_TO_CODE =  {v: k for k, v in CODE_TO_RC.items()}


# Index i holds the reader for representation code i (index 0 is unused).
READ_RC_METHOD = (None,) + tuple(globals()['read' + CODE_TO_RC[c]] for c in range(1, len(CODE_TO_RC) + 1))


def readByRC(c, stream):
    """Given an Rep code in integer, read a single value from stream."""
    if c < 1 or c >= len(READ_RC_METHOD):
        raise Exception('Unexpected rc code :{}'.format(c))
    return READ_RC_METHOD[c](stream)


# ---------------------------------------------------------------------------
# Vectorized (numpy) decoding of fixed-size representation codes.
#
# RP66 V1 is big-endian. For each fixed-size code that decodes to a plain number we keep the numpy dtype used to
# read its raw bytes and, for the non IEEE formats, a function converting the raw integers to float64.
# ---------------------------------------------------------------------------

def _np_fshort(raw):
    raw = raw.astype(np.int32)
    m = raw >> 4
    m = np.where(m & 0x800, m - 0x1000, m)
    return np.ldexp(m.astype(np.float64), (raw & 0xF) - 11)


def _np_isingl(raw):
    raw = raw.astype(np.int64)
    frac = (raw & 0x00FFFFFF).astype(np.float64)
    value = np.ldexp(frac, 4 * (((raw >> 24) & 0x7F) - 64) - 24)
    return np.where(raw & 0x80000000, -value, value)


def _np_vsingl(raw):
    raw = raw.astype(np.int64)
    v = ((raw & 0xFF00FF00) >> 8) | ((raw & 0x00FF00FF) << 8)
    exp = (v >> 23) & 0xFF
    value = np.ldexp(((v & 0x7FFFFF) | 0x800000).astype(np.float64), exp - 152)
    value = np.where(exp == 0, 0.0, value)
    return np.where(((v & 0x80000000) != 0) & (exp != 0), -value, value)


# rep code -> numpy dtype of the raw bytes
RC_RAW_DTYPE = {
    1: np.dtype('>u2'),     # FSHORT  (converted by _np_fshort)
    2: np.dtype('>f4'),     # FSINGL
    5: np.dtype('>u4'),     # ISINGL  (converted by _np_isingl)
    6: np.dtype('>u4'),     # VSINGL  (converted by _np_vsingl)
    7: np.dtype('>f8'),     # FDOUBL
    10: np.dtype('>c8'),    # CSINGL
    11: np.dtype('>c16'),   # CDOUBL
    12: np.dtype('>i1'),    # SSHORT
    13: np.dtype('>i2'),    # SNORM
    14: np.dtype('>i4'),    # SLONG
    15: np.dtype('>u1'),    # USHORT
    16: np.dtype('>u2'),    # UNORM
    17: np.dtype('>u4'),    # ULONG
    26: np.dtype('>u1'),    # STATUS
}

RC_NUMPY_CONVERT = {1: _np_fshort, 5: _np_isingl, 6: _np_vsingl}


def decodeRawRC(c, raw):
    """Convert an array read with RC_RAW_DTYPE[c] into its decoded values."""
    conv = RC_NUMPY_CONVERT.get(c)
    return conv(raw) if conv is not None else raw


def readByRC_vectorized(c, stream, count):
    """
    Read multiple values of the same representation code efficiently using numpy.

    Fixed-size numeric codes (see RC_RAW_DTYPE) are decoded in a single numpy.frombuffer call and returned as a numpy
    array. Other codes (variable length or object values such as UVARI, ASCII, OBNAME, FSING1, DTIME...) fall back to
    element-by-element reading and are returned as a list.

    :param c: Representation code (int)
    :param stream: Input stream
    :param count: Number of values to read
    :return: numpy array or list of values
    """
    if count <= 0:
        return np.array([])

    dtype = RC_RAW_DTYPE.get(c)
    if dtype is None:
        return [readByRC(c, stream) for _ in range(count)]

    total_bytes = dtype.itemsize * count
    data = stream.read(total_bytes)
    if len(data) != total_bytes:
        raise Exception(f'Not enough bytes left for {count} values of type {CODE_TO_RC[c]}')
    return decodeRawRC(c, np.frombuffer(data, dtype=dtype))
