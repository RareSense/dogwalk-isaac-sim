"""Encode the native game frames and audio, even when the macOS AVI header has the desktop size."""

import argparse
from io import BytesIO
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image


def encode(source, output, start_frame):
    with source.open("rb") as avi, TemporaryDirectory() as scratch:
        header = avi.read(4096)
        video = header.index(b"vids")
        scale, rate = struct.unpack_from("<II", header, video + 20)
        audio = header.index(b"strf", header.index(b"auds")) + 8
        codec, channels, hz, _, _, bits = struct.unpack_from("<HHIIHH", header, audio)
        if codec not in (1, 65534) or bits != 32:
            raise ValueError("Expected DOGWALK's 32-bit PCM movie audio")
        avi.seek(header.index(b"movi") + 4)
        frames = Path(scratch) / "frames.mjpg"
        sound = Path(scratch) / "audio.pcm"
        width = height = number = 0
        with frames.open("wb") as pictures, sound.open("wb") as samples:
            while chunk := avi.read(8):
                tag, size = struct.unpack("<4sI", chunk)
                if tag == b"idx1":
                    break
                payload = avi.read(size)
                avi.seek(size % 2, 1)
                if tag in (b"00db", b"00dc"):
                    number += 1
                    if number <= start_frame:
                        continue
                    with Image.open(BytesIO(payload)) as frame:
                        width, height = max(width, frame.width), max(height, frame.height)
                    pictures.write(payload)
                elif tag == b"01wb" and number > start_frame:
                    samples.write(payload)
        if not width or not sound.stat().st_size:
            raise ValueError("No picture or sound in the selected frames")
        # H.264 4:2:0 needs even dimensions. Pad the native pixels without stretching them.
        padding = f"pad={width + width % 2}:{height + height % 2}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "mjpeg", "-framerate", f"{rate}/{scale}",
                        "-i", str(frames), "-f", "s32le", "-ar", str(hz), "-ac", str(channels), "-i", str(sound),
                        "-vf", padding, "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                        "-metadata", "comment=(CC) Blender Foundation | studio.blender.org/dogwalk. Live robotics adaptation.",
                        str(output)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start-frame", type=int, default=0, help="Number of leading frames to skip")
    args = parser.parse_args()
    encode(args.source, args.output, args.start_frame)
