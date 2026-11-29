"""Stage the Ubuntu 24.04 data stream from a verified upstream release ZIP."""

import sys
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZipFile


if __name__ == "__main__":
    source, directory, release = sys.argv[1:]
    filename = "ssg-ubuntu2404-ds.xml"
    with ZipFile(source) as archive:
        with archive.open(f"scap-security-guide-{release}/{filename}") as data:
            with (Path(directory) / filename).open("wb") as output:
                copyfileobj(data, output)
