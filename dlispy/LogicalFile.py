import csv
import json
import os
import numpy as np

from .LogicalRecord import *
from .Component import Object
from .common import myLogger, endPos, ComplexEncoder, JsonAble
import collections
from . import RCReader as reader

logger = myLogger('LogicalFile')


SimpleFrame = collections.namedtuple('SimpleFrame', 'ObName ChannelNames Channels Encrypted')
SimpleChannel = collections.namedtuple('SimpleChannel', 'ObName RepCode Dimension Units NumOfValue')


class FrameArray(object):
    """
    Columnar (numpy) representation of all the FData of one frame.

    Attributes:
        name            -   ObName of the frame.

        frameNumbers    -   1-D numpy array with the frame number of each row.

        channels        -   list of :class:`SimpleChannel`, one per column.

        values          -   list of numpy arrays, one per channel, in the same order as ``channels``. A channel with a
                            single value has shape ``(n,)``, a channel with several values (dimension) has shape
                            ``(n, NumOfValue)``: high dimension values are squeezed to one dimension, like in
                            :class:`FrameData`.
    """

    def __init__(self, name, frameNumbers, channels, values):
        self.name = name
        self.frameNumbers = frameNumbers
        self.channels = channels
        self.values = values

    def __len__(self):
        return len(self.frameNumbers)

    @property
    def channelNames(self):
        """Identifiers of the channels, in column order."""
        return [c.ObName.identifier for c in self.channels]

    def __getitem__(self, key):
        """Column by index, channel identifier (str) or channel ObName."""
        if isinstance(key, int):
            return self.values[key]
        for c, v in zip(self.channels, self.values):
            if (c.ObName.identifier == key) if isinstance(key, str) else (c.ObName == key):
                return v
        raise KeyError(key)

    def toDict(self):
        """A dict channel identifier -> numpy array (later channels win if identifiers repeat)."""
        return {c.ObName.identifier: v for c, v in zip(self.channels, self.values)}

    def toFrameDataList(self):
        """Convert to the row oriented list of :class:`FrameData` (slower, kept for compatibility)."""
        columns = [v.tolist() for v in self.values]
        result = []
        for fn, row in zip(self.frameNumbers.tolist(), zip(*columns)):
            fd = FrameData(fn)
            fd.slots = list(row)
            result.append(fd)
        return result

    def __str__(self):
        return "FrameArray[name:{} rows:{} channels:{}]".format(self.name, len(self), len(self.channels))


class LogicalFile(JsonAble):
    """Represent Logical File

    Attributes:
        eflrList    -   The list of EFLRs

        frameArrays -   A dict with key as frame name and value a :class:`FrameArray`, the columnar (numpy) data of
                        the frame. This is the fast way to access the frame data.

        frameDataDict   -   A dict with key as frame name and value is a list of FrameData for this frame. Built on
                            first access from ``frameArrays``.

        noformList  -   All the noformat IFLR in this Logical file.
    """

    def __init__(self, eflrSegList, iflrSegList, fs, eflrOnly = False):
        """
        Parse a Logical file.

        :type eflrSegList: list
        :param eflrSegList: all the eflr segments list

        :type iflrSegList: list
        :param iflrSegList: all the iflr segments list

        :type fs: FileIO
        :param fs: File stream (or in-memory buffer) of the original DLIS file. Since the body part of IFLR segment will be loaded when needed, so we still need the file stream.

        :type eflrOnly: bool
        :param eflrOnly: If only parse EFLR. When it is true, only EFLR is loaded in this Logical File.
        """

        self.eflrList = []
        self.simpleFrames = {}
        self.simpleChannels = {}
        self.noformList = []
        self._resetFrameData()

        logger.info("Start parsing %s EFLR Segments", len(eflrSegList))
        tmpEflrSegList = []
        # First, parse all EFLRs.
        for eflrSeg in eflrSegList:
            tmpEflrSegList.append(eflrSeg)
            if eflrSeg.hasSucc is False:
                _check_lr_seg(tmpEflrSegList)
                self._parseEFLR(tmpEflrSegList, fs = fs)
                tmpEflrSegList = []
        logger.info("End parsing EFLR Segments, in total %s LRs ", len(self.eflrList))

        self.iflrSegList = iflrSegList

        if eflrOnly is False:
            self.loadIFLR(fs)

    def _resetFrameData(self):
        self.frameArrays = {}
        # Frames that could not be decoded in a vectorized way, as lists of FrameData.
        self._frameDataLists = {}
        # Frame names in order of first appearance in the file.
        self._frameOrder = []
        self._frameDataDict = None

    @property
    def frameDataDict(self):
        """
        A dict with key as frame name and value is a list of :class:`FrameData` for this frame. It is built from
        :attr:`frameArrays` on first access, prefer :attr:`frameArrays` for performance.
        """
        if self._frameDataDict is None:
            d = {}
            for name in self._frameOrder:
                if name in self.frameArrays:
                    d[name] = self.frameArrays[name].toFrameDataList()
                else:
                    d[name] = self._frameDataLists[name]
            self._frameDataDict = d
        return self._frameDataDict

    @frameDataDict.setter
    def frameDataDict(self, value):
        self._frameDataDict = value

    def loadIFLR(self, fs):
        """
        A method to load all the IFLRs in this logical file. This can be called if eflrOnly is set to False when created.

        :param fs: The DLIS file object (or an in-memory buffer of the whole file).

        :return: None. But the frameArrays and frameDataDict attributes will be loaded.
        """
        logger.info("Start parsing %s IFLR Segments", len(self.iflrSegList))
        self._resetFrameData()
        self.noformList = []

        # Raw bytes of the FData records, concatenated per frame in a single buffer (no per record copy kept),
        # decoded at once at the end.
        buffers = {}
        lengths = {}
        frameNumbers = {}
        tmpIflrSegList = []
        for iflrSeg in self.iflrSegList:
            tmpIflrSegList.append(iflrSeg)
            if iflrSeg.hasSucc:
                continue
            first = tmpIflrSegList[0]
            if len(tmpIflrSegList) == 1:
                lrBytes = first.readBody(fs)
            else:
                lrBytes = b''.join(seg.readBody(fs) for seg in tmpIflrSegList)
            tmpIflrSegList = []

            if first.lrType != 0:
                self._parseIFLRBytes(first.lrType, lrBytes)
                continue

            # FData: frame name and frame number, followed by the channel values.
            bStream = io.BytesIO(lrBytes)
            frameName = reader.readOBNAME(bStream)
            frameNumber = reader.readUVARI(bStream)
            if frameName not in self.simpleFrames:
                logger.warning("FData for unknown frame %s, skipped", frameName)
                continue
            if frameName not in buffers:
                buffers[frameName] = bytearray()
                lengths[frameName] = []
                frameNumbers[frameName] = []
                self._frameOrder.append(frameName)
            start = bStream.tell()
            buffers[frameName] += memoryview(lrBytes)[start:]
            lengths[frameName].append(len(lrBytes) - start)
            frameNumbers[frameName].append(frameNumber)

        for frameName in self._frameOrder:
            # pop: release each frame buffer as soon as it is decoded.
            self._decodeFrame(frameName, buffers.pop(frameName), lengths.pop(frameName), frameNumbers.pop(frameName))

    def _decodeFrame(self, frameName, buffer, lengths, frameNumbers):
        """Decode all the FData of one frame, vectorized when every channel has a fixed size representation."""
        simpleFrame = self.simpleFrames[frameName]
        channels = self._getSimpleChannelsFromFrame(frameName)
        if simpleFrame.Encrypted is not None and simpleFrame.Encrypted is True:
            logger.error("Encrypted FData, not supported")

        rowDtype = _frameDtype(channels)
        if rowDtype is not None and rowDtype.itemsize > 0 \
                and all(n == rowDtype.itemsize for n in lengths):
            raw = np.frombuffer(buffer, dtype=rowDtype)
            values = []
            for i, c in enumerate(channels):
                column = reader.decodeRawRC(c.RepCode, raw['f{}'.format(i)])
                # Native byte order and contiguous memory, independent from the joined buffer.
                values.append(np.ascontiguousarray(column, dtype=column.dtype.newbyteorder('=')))
            self.frameArrays[frameName] = FrameArray(frameName, np.array(frameNumbers, dtype=np.int64),
                                                     channels, values)
            return

        # Slow path: variable length representation codes or irregular records.
        fDataList = []
        offset = 0
        for n, frameNumber in zip(lengths, frameNumbers):
            fDataList.append(_decodeFData(channels, bytes(buffer[offset:offset + n]), frameNumber))
            offset += n
        self._frameDataLists[frameName] = fDataList

    def _dump(self, path, eflrOnly = False):
        """
        Dump current logical file as a combination of a json file which includes all Logical record and several csv
        each representing frame data for a particular frame

        :type path: str
        :param path: which directory to dump the file

        :type eflrOnly: bool
        :param eflrOnly: if only dump all EFLRs

        :return: None

        """
        if not os.path.exists(path):
            os.makedirs(path)
        self._writeJson(path)
        if eflrOnly is False:
            self._writeCsv(path)
            if len(self.noformList) == 0:
                return
            udlrPath = os.path.join(path, 'UnformattedDataLogicalRecords')
            if not os.path.exists(udlrPath):
                os.makedirs(udlrPath)
            for no in self.noformList: # type:UnformattedDataLR
                name = "{}_{}_{}".format(no.noformatObject.name.origin,
                                         no.noformatObject.name.copy, no.noformatObject.name.identifier)
                output_json = os.path.join(udlrPath, "{}.json".format(name))
                with open(output_json, 'w') as outfile:
                    data = {'CONSUMER-NAME':no.noformatObject.getAttrValue(NoFormat.CONSUMER_NAME),
                            'DESCRIPTION':no.noformatObject.getAttrValue(NoFormat.DESCRIPTION) }
                    json.dump(data, fp=outfile)

                output_bytes = os.path.join(udlrPath, name)
                with open(output_bytes, 'wb') as outfile:
                    outfile.write(no.data)


    def _writeJson(self, path):
        """
        Dump all logical record as a json file

        :param path: which directory to dump the file

        :return: None
        """
        file_name = '{}.json'.format(self.id.strip())
        output_file = os.path.join(path, file_name)
        with open(output_file, 'w') as outfile:
            json.dump(self.toJSON(), cls=ComplexEncoder, fp=outfile)


    def toJSON(self):
        """

        :return: A dict which only includes EFLR lists.

        """
        return {'ExplicitlyFormattedLogicalRecords': self.eflrList}


    def _writeCsv(self, path):
        """
           Dump all frame as csv files,  each csv representing frame data for a particular frame

           :param path: which directory to dump the file

           :return: None
           """
        for frameName in self._frameOrder:
            frame = self.simpleFrames[frameName]
            file_name = '{}_{}_{}.csv'.format(frameName.origin, frameName.copy, frameName.identifier)
            output_file = os.path.join(path, file_name)
            channels = frame.Channels
            columnNames = [channel.ObName.identifier + (', ' + channel.Units if channel.Units is not None else '')
                           for channel in channels]
            with open(output_file, 'w', newline='') as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow(['frameNumber'] + columnNames)
                if frameName in self.frameArrays:
                    fa = self.frameArrays[frameName]
                    columns = [v.tolist() for v in fa.values]
                    writer.writerows([fn, *row] for fn, row in zip(fa.frameNumbers.tolist(), zip(*columns)))
                else:
                    writer.writerows([fData.frameNumber, *fData.slots] for fData in self._frameDataLists[frameName])

    def __str__(self):
        return "LogicalFile[SeqNum:{} id:{} NumOfEFLR:{}]". \
            format(self.seqNum, self.id, len(self.eflrList))

    def _getSimpleChannelsFromFrame(self, frameName):
        """
        Retrieve Simple Channels with given frame name.

        :type frameName: ObName
        :param frameName: The target framename

        :return: the simple channels.

        """

        simpleFrame = self.simpleFrames[frameName]
        # Another lazy loading, if channel is not already loaded, then load them
        if len(simpleFrame.Channels) == 0 and len(simpleFrame.ChannelNames)>0:
            for channelName in simpleFrame.ChannelNames:
                simpleFrame.Channels.append(self.simpleChannels[channelName])
        return simpleFrame.Channels

    def _parseIFLR(self, lrSegList, fs):
        """
        Parse an IFLR, currently all EoD, FData and unform are parsed, FDatas and unforms are part of LogicalFile
        object, but not EoD since it doesn't provide any value for upper layer application.

        Note: :meth:`loadIFLR` decodes FData in a vectorized way and does not use this method.

        :param lrSegList: The segments list for this logical record.

        :return: None

        """
        assert(len(lrSegList)>0)
        lrBytes = b''.join(lrSeg.readBody(fs) for lrSeg in lrSegList)
        self._parseIFLRBytes(lrSegList[0].lrType, lrBytes)

    def _parseIFLRBytes(self, lrType, lrBytes):
        """Parse the body of an IFLR of the given type."""
        bStream = io.BytesIO(lrBytes)
        eof = len(lrBytes)
        match lrType:
            case 0:
                frameObjectName = reader.readOBNAME(bStream)
                channelObjectList = self._getSimpleChannelsFromFrame(frameObjectName)
                frameNumber = reader.readUVARI(bStream)
                fData = _decodeFData(channelObjectList, lrBytes[bStream.tell():], frameNumber)
                if frameObjectName not in self._frameDataLists:
                    self._frameDataLists[frameObjectName] = []
                    self._frameOrder.append(frameObjectName)
                self._frameDataLists[frameObjectName].append(fData)
                self._frameDataDict = None
            case 1:
                dataDescRef = reader.readOBNAME(bStream)
                noformatObject = None
                for eflr in self.eflrList:
                    if type(eflr) is not UdiEFLR:
                        continue
                    noformatObject = next((obj for obj in eflr.objects if obj.name == dataDescRef), None)
                    if noformatObject is not None:
                        break
                if noformatObject is None:
                    logger.error("Can't find noformat object")
                else:
                    self.noformList.append(UnformattedDataLR(noformatObject, lrBytes[bStream.tell():]))
            case 127:
                dataDescRef = reader.readOBNAME(bStream)
                # in some file, seems the data part of EoD IFLR is missing,
                # for example, BakerHughes/NO_6507_7-A-8/WL_RAW_NMR_MWD_1.DLIS
                if bStream.tell() == eof:
                    logger.warning("EoF without logical record type")
                    EoD(dataDescRef, None)
                else:
                    lrType = reader.readUSHORT(bStream)
                    assert(bStream.tell() == eof)
                    EoD(dataDescRef, lrType)
            case _:
                PrivateIFLR()


    def _parseEFLR(self, lrSegList, fs):
        """
        Parse an EFLR and append to eflr list in this :class:`LogicalFile.LogicalFile`.

        :param lrSegList: A list of :class:`LogicalRecordSegment.LogicalRecordSegment` which compose a LogicalRecord.

        :return: None

        """
        assert(len(lrSegList)>0)
        first = lrSegList[0]
        lr = None

        # For encrypted and private EFLR, we will skip its body byt only includes
        # its encrypt packet which has prodCode and payload.
        if first.lrType >11 and first.encrypted:
            lr = PrivateEncryptedEFLR(first._encryptPkt)
            self.eflrList.append(lr)
            return
        if first.lrType<0:
            raise Exception("Unknow EFLR type")

        # Put bodies of all LogicalRecordSegments together, so can we can parse the Set.
        bStream = io.BytesIO(b''.join(lrSeg.readBody(fs) for lrSeg in lrSegList))

        if first.lrType >11:
            lgSet = parseSet(bStream)
            lr = PrivateEFLR(lgSet, lgSet.objects)
            self.eflrList.append(lr)
            return

        eflrSet = parseSet(bStream)
        # TODO： Handle encrypted public EFLR, but we never see one so far.
        match first.lrType:
            case PublicEFLRType.FHLR.value:
                lr = FhlrEFLR(eflrSet, [FileHeader(obj) for obj in eflrSet.objects])
                assert(len(lr.objects) == 1)
            case PublicEFLRType.OLR.value:
                if eflrSet.type == 'ORIGIN':
                    lr = OlrEFLR(eflrSet, [Origin(obj) for obj in eflrSet.objects])
                elif eflrSet.type == 'WELL-REFERENCE-POINT':
                    lr = OlrEFLR(eflrSet, [WellReferencePoint(obj) for obj in eflrSet.objects])
            case PublicEFLRType.AXIS.value:
                lr = AxisEFLR(eflrSet, [Axis(obj) for obj in eflrSet.objects])
            case PublicEFLRType.CHANNL.value:
                channels = [Channel(obj) for obj in eflrSet.objects]
                lr = ChannelEFLR(eflrSet, channels)
                for c in channels:
                    self.simpleChannels[c.name] = \
                        SimpleChannel(c.name, c.getAttrValue(Channel.REPRESENTATION_CODE), c.getAttr(Channel.DIMENSION),
                                      c.getAttrValue(Channel.UNITS), _calculate_num_of_value(c.getAttr(Channel.DIMENSION)))
            case PublicEFLRType.FRAME.value:
                if eflrSet.type == 'FRAME':
                    frames = [Frame(obj) for obj in eflrSet.objects]
                    lr = FrameEFLR(eflrSet, frames)
                    for f in frames:
                        channelNames = f.getAttrValue(Frame.CHANNELS)
                        if type(channelNames) is not list:
                            channelNames = [channelNames]
                        self.simpleFrames[f.name] = \
                            SimpleFrame(f.name, channelNames, [], f.getAttrValue(Frame.ENCRYPTED))
                elif eflrSet.type == 'PATH':
                    lr = FrameEFLR(eflrSet, [Path(obj) for obj in eflrSet.objects])
                else:
                    logger.warning("Other frame set type:{}".format(eflrSet))
            case PublicEFLRType.STATIC.value:
                lr = StaticEFLR.getInstance(eflrSet)
            case PublicEFLRType.SCRIPT.value:    # SCRIPT
                lr = ScriptEFLR(eflrSet, [Comment(obj) for obj in eflrSet.objects])
            case PublicEFLRType.UPDATE.value: # UPDATE
                lr = UpdateEFLR(eflrSet, [Update(obj) for obj in eflrSet.objects])
            case PublicEFLRType.UDI.value: #UDI
                lr = UdiEFLR(eflrSet, [NoFormat(obj) for obj in eflrSet.objects])
            case PublicEFLRType.LNAME.value:
                lr = LongNameEFLR(eflrSet, [LongName(obj) for obj in eflrSet.objects])
            case PublicEFLRType.SPEC.value:
                lr = SpecEFLR(eflrSet, [SpecObject(obj) for obj in eflrSet.objects])
            case PublicEFLRType.DICT.value:
                lr = DictEFLR(eflrSet, eflrSet.objects)
        self.eflrList.append(lr)


    @property
    def seqNum(self):
        """
        :return: The Sequence number of this logical file
        """
        # FHLR only has single object
        return self.eflrList[0].objects[0].getAttrValue(FileHeader.SEQUENCE_NUMBER)

    @property
    def id(self):
        """
        :return: ID of this logical file
        """
        return self.eflrList[0].objects[0].getAttrValue(FileHeader.ID)


def _frameDtype(channels):
    """
    Build the numpy structured dtype of one row (FData) of a frame, or None if a channel has no fixed size
    numeric representation code. Field ``f<i>`` holds the raw value(s) of channel i.
    """
    fields = []
    for i, c in enumerate(channels):
        dtype = reader.RC_RAW_DTYPE.get(c.RepCode)
        if dtype is None or not isinstance(c.NumOfValue, int) or c.NumOfValue < 1:
            return None
        fields.append(('f{}'.format(i), dtype, (c.NumOfValue,)) if c.NumOfValue > 1 else ('f{}'.format(i), dtype))
    return np.dtype(fields)


def _decodeFData(channels, payload, frameNumber):
    """Decode the channel values of one FData record value by value (slow path)."""
    bStream = io.BytesIO(payload)
    eof = len(payload)
    fData = FrameData(frameNumber)
    while bStream.tell() < eof:
        for c in channels:
            if c.NumOfValue > 1:
                slot = reader.readByRC_vectorized(c.RepCode, bStream, c.NumOfValue)
                fData.slots.append(slot.tolist() if isinstance(slot, np.ndarray) else slot)
            else:
                fData.slots.append(reader.readByRC(c.RepCode, bStream))
    return fData


def _calculate_num_of_value(dimensionAttr):
    """
    Based on dimension information, caculate how many size of the list when squeeze
     the high dimension value into single dimension array.

    :param dimensionAttr: The dimension attribute

    :return: An integer which specifies the size of one dimension arry

    """
    if dimensionAttr is None or dimensionAttr.value is None:
        return 1
    if dimensionAttr.count > 1:  # multi dimension channel
        return int(np.prod(dimensionAttr.value))
    else:
        return dimensionAttr.value


def _check_lr_seg(tmpList):
    """
    Helper method to validate the LR Segment.

    :param tmpList: List of LRSegment

    :return: None. In case of error, assert will fail.

    """
    assert(len(tmpList)>0)
    assert(tmpList[0].hasPred is False)
    for i in range(len(tmpList)):
        if i == 0:
            assert(tmpList[i].hasPred is False)
        else:
            assert(tmpList[i].hasPred is True)
        assert(tmpList[i].encrypted == tmpList[0].encrypted)
        assert(tmpList[i].isEFLR == tmpList[0].isEFLR)
        assert(tmpList[i].hasTrailingLength == tmpList[0].hasTrailingLength)
