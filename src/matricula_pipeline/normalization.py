"""Inspect and convert uploads into verified durable local media."""

import json
import shutil
import subprocess
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pillow_heif
from PIL import Image, ImageOps
from pypdf import PdfReader


class MediaError(ValueError):
    """The selected input cannot become supported, faithful local material."""


@dataclass(frozen=True)
class PreparedMedia:
    path: Path
    kind: str
    mime: str
    width: int = 0
    height: int = 0
    metadata: str = "{}"


CANCEL_CHECK: ContextVar[Callable[[], bool] | None] = ContextVar(
    "media_cancel", default=None
)


def run_media(arguments: list[str], timeout: float = 600) -> str:
    try:
        process = subprocess.Popen(
            arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
    except FileNotFoundError as error:
        raise MediaError("Za zvok in video namesti FFmpeg in FFprobe.") from error
    deadline = time.monotonic() + timeout
    try:
        while True:
            cancelled = CANCEL_CHECK.get()
            if cancelled and cancelled():
                raise MediaError("Obdelava je preklicana.")
            if time.monotonic() > deadline:
                raise MediaError("Obdelava je presegla časovno omejitev.")
            try:
                output, _error = process.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode:
            raise MediaError(
                "Datoteke ni mogoče preveriti ali pretvoriti v dovoljen format."
            )
        return output.decode("utf-8", errors="replace")
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def probe(path: Path) -> dict[str, object]:
    return cast(
        dict[str, object],
        json.loads(
            run_media(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-show_streams",
                    "-show_format",
                    "-of",
                    "json",
                    str(path),
                ],
                30,
            )
        ),
    )


def normalize(source: Path, work: Path, max_duration: float) -> PreparedMedia:
    with source.open("rb") as stream:
        header = stream.read(32)
    if header.startswith(b"%PDF-"):
        try:
            reader = PdfReader(source, strict=True)
            if reader.is_encrypted or not reader.pages:
                raise MediaError("Šifriran ali prazen PDF ni podprt.")
            for page in reader.pages:
                _ = page.mediabox
        except MediaError:
            raise
        except Exception as error:
            raise MediaError("PDF ni veljaven.") from error
        target = work / "result.pdf"
        shutil.copyfile(source, target)
        return PreparedMedia(target, "document", "application/pdf")
    heif = (
        len(header) >= 12
        and header[4:8] == b"ftyp"
        and header[8:12]
        in {
            b"heic",
            b"heix",
            b"hevc",
            b"hevx",
            b"mif1",
            b"msf1",
            b"heif",
        }
    )
    if header.startswith((b"\xff\xd8", b"\x89PNG")) or heif:
        try:
            if heif:
                container = pillow_heif.open_heif(source, convert_hdr_to_8bit=False)  # pyright: ignore[reportUnknownMemberType]
                info = cast(dict[str, object], container.info)
                if len(container) != 1 or info.get("bit_depth", 8) != 8:
                    raise MediaError(
                        "Večslikovni ali HDR HEIF ni podprt. Izberi "
                        "običajno 8-bitno fotografijo."
                    )
                image = container.to_pillow()
                original_format = "HEIF"
            else:
                with Image.open(source) as opened:
                    if getattr(opened, "n_frames", 1) != 1:
                        raise MediaError("Animirana ali večslikovna slika ni podprta.")
                    opened.load()
                    original_format = opened.format
                    image = opened.copy()
            if image.width * image.height > 80_000_000:
                raise MediaError("Slika presega mejo 80 milijonov pik.")
            orientation = image.getexif().get(274, 1)
            capture = image.getexif().get(36867)
            descriptive = {
                name: str(image.getexif()[tag])
                for tag, name in (
                    (270, "description"),
                    (315, "artist"),
                    (33432, "copyright"),
                )
                if tag in image.getexif()
            }
            icc = image.info.get("icc_profile")
            image = ImageOps.exif_transpose(image)
            alpha = "A" in image.getbands() or "transparency" in image.info
            extension = ".png" if alpha or original_format == "PNG" else ".jpg"
            target = work / ("result" + extension)
            if not heif and orientation in (None, 1):
                shutil.copyfile(source, target)
            elif extension == ".png":
                image.save(
                    target, "PNG", icc_profile=icc if isinstance(icc, bytes) else None
                )
            else:
                image.convert("RGB").save(
                    target,
                    "JPEG",
                    quality=92,
                    subsampling=0,
                    icc_profile=icc if isinstance(icc, bytes) else None,
                )
            with Image.open(target) as verified:
                verified.load()
                width, height = verified.size
            metadata = json.dumps(
                {
                    "capture_date": str(capture) if capture else None,
                    **descriptive,
                    "converted": heif or orientation not in (None, 1),
                },
                ensure_ascii=False,
            )
            return PreparedMedia(
                target,
                "image",
                "image/png" if extension == ".png" else "image/jpeg",
                width,
                height,
                metadata,
            )
        except MediaError:
            raise
        except Exception as error:
            raise MediaError(
                "Slike ni mogoče zvesto prebrati ali pretvoriti."
            ) from error
    info = probe(source)
    streams = cast(list[dict[str, object]], info.get("streams", []))
    fmt = cast(dict[str, object], info.get("format", {}))
    try:
        duration = float(cast(str, fmt.get("duration", "0")))
    except (ValueError, TypeError) as error:
        raise MediaError("Trajanja posnetka ni mogoče preveriti.") from error
    if not 0 < duration <= max_duration:
        raise MediaError(
            "Posnetek nima veljavnega trajanja ali presega nastavljeno mejo."
        )
    if not any(name in str(fmt.get("format_name")) for name in ("mp3", "mov")):
        raise MediaError("Podprti so MP3 ter vsebniki MOV in MP4.")
    video = [
        s
        for s in streams
        if s.get("codec_type") == "video"
        and cast(dict[str, object], s.get("disposition", {})).get("attached_pic") != 1
    ]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    other = [s for s in streams if s.get("codec_type") not in {"video", "audio"}]
    if other or len(video) > 1 or len(audio) > 1 or not (video or audio):
        raise MediaError(
            "Več video/zvočnih tokov, podnapisi ali podatkovni tokovi niso podprti."
        )
    if video:
        stream = video[0]
        if stream.get("pix_fmt") not in {
            "yuv420p",
            "yuv422p",
            "yuv444p",
            "rgb24",
            "bgr24",
        } or stream.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
            raise MediaError("HDR ali posebna bitna globina videa ni podprta.")
        compatible = (
            header[4:8] == b"ftyp"
            and b"qt" not in header[8:12]
            and stream.get("codec_name") == "h264"
            and stream.get("pix_fmt") == "yuv420p"
            and (not audio or audio[0].get("codec_name") == "aac")
        )
        target = work / "result.mp4"
        if compatible:
            shutil.copyfile(source, target)
        else:
            args = [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-c:v",
                "libx264",
                "-crf",
                "20",
                "-preset",
                "medium",
                "-vf",
                "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(target),
            ]
            run_media(args)
        result = probe(target)
        final_streams = cast(list[dict[str, object]], result["streams"])
        if any(s.get("codec_name") not in {"h264", "aac"} for s in final_streams):
            raise MediaError("Končni MP4 nima dovoljenih kodekov.")
        run_media(
            ["ffmpeg", "-v", "error", "-nostdin", "-i", str(target), "-f", "null", "-"]
        )
        return PreparedMedia(
            target,
            "video",
            "video/mp4",
            metadata=json.dumps({"duration": duration, "converted": not compatible}),
        )
    target = work / "result.mp3"
    if audio[0].get("codec_name") == "mp3" and str(fmt.get("format_name")) == "mp3":
        shutil.copyfile(source, target)
    else:
        run_media(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(source),
                "-map",
                "0:a:0",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(target),
            ]
        )
    run_media(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(target), "-f", "null", "-"]
    )
    return PreparedMedia(
        target, "audio", "audio/mpeg", metadata=json.dumps({"duration": duration})
    )
