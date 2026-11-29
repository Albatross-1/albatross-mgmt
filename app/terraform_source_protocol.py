import re


MAX_FILES = 64
MAX_FILE_BYTES = 192 * 1024
MAX_SOURCE_BYTES = 512 * 1024
MAX_OUTPUT_BYTES = 384 * 1024
MAX_MESSAGE_BYTES = 4 * 1024 * 1024
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
SOCKET_TIMEOUT = 100
PREVIEW_OVERRIDE = "albatross_preview_override.tf.json"
TF_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}\.tf(?:\.json)?")


def validate_source_files(files):
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError("Invalid source file list")
    names = set()
    total = 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {"path", "content"}:
            raise ValueError("Invalid source file")
        name, content = item["path"], item["content"]
        if not isinstance(name, str) or not TF_NAME.fullmatch(name) or name in names or name == PREVIEW_OVERRIDE:
            raise ValueError("Invalid or repeated source file name")
        if not isinstance(content, str):
            raise ValueError("Invalid source file content")
        size = len(content.encode("utf-8"))
        if size > MAX_FILE_BYTES:
            raise ValueError("A source file is too large")
        total += size
        names.add(name)
    if total > MAX_SOURCE_BYTES:
        raise ValueError("The source files are too large")
