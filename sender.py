"""WebCam Stream sender without a window. The protocol is described at
https://github.com/LatheshShetty30/WebCamFeed_WebRTC/blob/main/docs/CUSTOM_SENDER.md

    python sender.py --settings path/to/WebcamStreamSettings.asset --camera "Camera name"
    python sender.py --settings path/to/WebcamStreamSettings.asset --test-pattern
"""
import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import os
import struct

from aiortc import (RTCConfiguration, RTCPeerConnection, RTCSessionDescription,
                    VideoStreamTrack)
from aiortc.contrib.media import MediaPlayer, MediaRelay
from aiortc.sdp import candidate_from_sdp
from av import VideoFrame

MAX_MESSAGE = 64 * 1024
MAX_PENDING = 4  # connections that have not proven they hold the key


def read_key(path):
    with open(path, encoding="utf-8") as settings:
        for line in settings:
            name, _, value = line.strip().partition(": ")
            if name == "pairingKey" and value:
                return value.strip("'\"")
    raise SystemExit("No pairingKey in " + path)


def mac(key, text):
    digest = hmac.new(key.encode(), text.encode(), hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


class Signaling:
    """Framing and authentication for one viewer connection (sender side)."""

    def __init__(self, reader, writer, key):
        self.reader, self.writer, self.key = reader, writer, key
        self.sender_nonce = base64.b64encode(os.urandom(16)).decode()
        self.viewer_nonce = ""
        self.sent = 0
        self.received = 0

    def sign(self, message, direction, sequence):
        fields = [self.sender_nonce, self.viewer_nonce, direction, str(sequence),
                  message.get("type") or "", message.get("data") or "",
                  message.get("mid") or "", str(message.get("mLine", 0))]
        # The C# side counts UTF-16 code units, not Python code points.
        return mac(self.key, "".join(
            "%d:%s" % (len(f.encode("utf-16-le")) // 2, f) for f in fields))

    def write(self, message):
        body = json.dumps(message).encode()
        self.writer.write(struct.pack(">I", len(body)) + body)

    def hello(self):
        self.write({"type": "hello", "nonce": self.sender_nonce})

    def send(self, kind, data):
        message = {"type": kind, "data": data, "mid": "", "mLine": 0}
        message["mac"] = self.sign(message, "S", self.sent)
        self.sent += 1
        self.write(message)

    async def receive(self):
        length = struct.unpack(">I", await self.reader.readexactly(4))[0]
        if not 0 < length <= MAX_MESSAGE:
            raise ValueError("bad message length")
        message = json.loads(await self.reader.readexactly(length))
        if message.get("type") == "join" and not self.viewer_nonce:
            self.viewer_nonce = message.get("nonce") or ""
        expected = self.sign(message, "V", self.received)
        if not hmac.compare_digest(expected, message.get("mac") or ""):
            raise ValueError("wrong pairing key or altered message")
        self.received += 1
        return message


class TestPattern(VideoStreamTrack):
    """Moving bar, so the connection can be tested without a camera."""

    async def recv(self):
        pts, time_base = await self.next_timestamp()
        width, height = 640, 480
        x = (pts // 900) % (width - 40)
        row = bytes((40, 40, 40)) * x + bytes((0, 200, 255)) * 40 + bytes((40, 40, 40)) * (width - x - 40)
        frame = VideoFrame(width, height, "rgb24")
        plane = frame.planes[0]
        plane.update(row.ljust(plane.line_size, b"\0") * height)
        frame.pts, frame.time_base = pts, time_base
        return frame


class Discovery(asyncio.DatagramProtocol):
    def __init__(self, key, port):
        self.key, self.port = key, port

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, address):
        query = data.decode("ascii", "ignore")
        prefix = "WEBCAMSTREAM?1:"
        if len(query) > 64 or not query.startswith(prefix):
            return
        proof = mac(self.key, "discovery\n%s\n%d" % (query[len(prefix):], self.port))
        reply = "WEBCAMSTREAM!1:%d:%s" % (self.port, proof)
        self.transport.sendto(reply.encode(), address)


class Sender:
    def __init__(self, key, source):
        self.key, self.source = key, source
        self.relay = MediaRelay()
        self.viewer = None  # (writer, peer) of the current viewer
        self.pending = []  # writers of connections still to be authenticated
        self.status = "Waiting for a headset"

    def set_status(self, text):
        self.status = text
        print(text, flush=True)

    async def drop_viewer(self):
        if self.viewer:
            writer, peer = self.viewer
            self.viewer = None
            writer.close()
            await peer.close()

    async def handle(self, reader, writer):
        link = Signaling(reader, writer, self.key)
        peer = None
        try:
            # Drop the oldest, so idle sockets cannot lock out the real headset.
            if len(self.pending) >= MAX_PENDING:
                self.pending.pop(0).close()
            self.pending.append(writer)
            try:
                link.hello()
                join = await asyncio.wait_for(link.receive(), 5)
            finally:
                if writer in self.pending:
                    self.pending.remove(writer)
            if join["type"] != "join":
                return

            # Only an authenticated viewer may replace the current one.
            await self.drop_viewer()
            peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))  # LAN only
            self.viewer = (writer, peer)
            peer.addTrack(self.relay.subscribe(self.source, buffered=False))

            @peer.on("connectionstatechange")
            async def state_changed():
                if self.viewer and self.viewer[1] is peer:
                    self.set_status("Viewer: " + peer.connectionState)
                if peer.connectionState == "failed":
                    writer.close()

            # aiortc gathers its candidates here and puts them in the SDP.
            await peer.setLocalDescription(await peer.createOffer())
            link.send("offer", peer.localDescription.sdp)

            while True:
                message = await link.receive()
                if message["type"] == "answer":
                    await peer.setRemoteDescription(
                        RTCSessionDescription(message["data"], "answer"))
                elif message["type"] == "ice" and message.get("data"):
                    candidate = candidate_from_sdp(message["data"].split(":", 1)[1])
                    candidate.sdpMid = message.get("mid")
                    candidate.sdpMLineIndex = message.get("mLine", 0)
                    await peer.addIceCandidate(candidate)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError) as error:
            print("Connection ended:", error or type(error).__name__, flush=True)
        finally:
            writer.close()
            if peer:
                if self.viewer and self.viewer[1] is peer:
                    self.viewer = None
                    self.set_status("Viewer disconnected. Waiting for a headset")
                await peer.close()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, help="WebcamStreamSettings.asset of the viewer build")
    parser.add_argument("--camera", help="camera name (Windows) or device path such as /dev/video0 (Linux)")
    parser.add_argument("--test-pattern", action="store_true", help="send a test picture, no camera")
    parser.add_argument("--port", type=int, default=47800)
    parser.add_argument("--discovery-port", type=int, default=47801)
    args = parser.parse_args()

    if args.test_pattern:
        source = TestPattern()
    elif args.camera:
        options = {"video_size": "1280x720", "framerate": "30"}
        if os.name == "nt":
            source = MediaPlayer("video=" + args.camera, format="dshow", options=options).video
        else:
            source = MediaPlayer(args.camera, format="v4l2", options=options).video
    else:
        parser.error("give --camera or --test-pattern")

    key = read_key(args.settings)
    sender = Sender(key, source)
    await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: Discovery(key, args.port), local_addr=("0.0.0.0", args.discovery_port))
    server = await asyncio.start_server(sender.handle, "0.0.0.0", args.port)
    print("Waiting for a headset on port", args.port)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
