"""Reject packaged credentials or an upstream API/Firebase configuration."""

import re
import sys
import zipfile
from pathlib import PurePosixPath

BLOCKED_FILES = {".env", "key.properties", "google-services.json", "googleservice-info.plist"}
BLOCKED_SUFFIXES = {".jks", ".keystore", ".p12", ".pfx", ".pem"}
MARKERS = (
    b"api.bottlecrm.io",
    b"bottlecrm-io.firebasestorage.app",
)
PRIVATE_KEY = re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")


def verify(path):
    with zipfile.ZipFile(path) as archive:
        if not archive.read("assets/BottleCRM-LICENSE").strip():
            raise ValueError("missing license in APK")
        for entry in archive.infolist():
            name = PurePosixPath(entry.filename.lower())
            if name.name in BLOCKED_FILES or name.suffix in BLOCKED_SUFFIXES:
                raise ValueError("unexpected configuration file in APK")
            data = archive.read(entry)
            for marker in MARKERS:
                if marker in data or marker.decode().encode("utf-16le") in data:
                    raise ValueError("unexpected configuration in APK")
            if PRIVATE_KEY.search(data):
                raise ValueError("unexpected private key in APK")
            if re.search(rb"AIza[0-9a-zA-Z_-]{35}", data):
                raise ValueError("unexpected Google API key in APK")


if __name__ == "__main__":
    verify(sys.argv[1])
