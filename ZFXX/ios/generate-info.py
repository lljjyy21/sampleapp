"""Generate the app's Info.plist from the shared server configuration during Xcode builds."""
import json
import plistlib
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


def generate(template, config, destination, configuration, environment=""):
    mode = "production" if configuration == "Release" else environment or "development"
    if mode not in {"production", "development"}:
        raise ValueError("Unknown ZFXX_ENVIRONMENT")
    settings = json.loads(config.read_text(encoding="utf-8-sig"))
    raw = settings["productionOrigin"] if mode == "production" else settings["development"]["iosOrigin"]
    if not isinstance(raw, str) or not re.fullmatch(r"https?://[a-zA-Z0-9.-]+(?::[0-9]+)?/?", raw):
        raise ValueError(f"Configure the {mode} service origin in server/client-endpoints.json")
    parts = urlsplit(raw)
    if not parts.hostname or parts.port == 0:
        raise ValueError("Invalid endpoint host or port")
    local_http = mode == "development" and parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost"}
    if parts.scheme != "https" and not local_http:
        raise ValueError("Only a development loopback origin may use HTTP")
    with template.open("rb") as source:
        info = plistlib.load(source)
    info["ZFXXServiceOrigin"] = raw.rstrip("/")
    transport = {"NSAllowsArbitraryLoads": False}
    if local_http:
        transport["NSExceptionDomains"] = {parts.hostname: {"NSExceptionAllowsInsecureHTTPLoads": True}}
    info["NSAppTransportSecurity"] = transport
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as output:
        plistlib.dump(info, output, sort_keys=False)


if __name__ == "__main__":
    try:
        generate(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:])
    except (OSError, KeyError, ValueError) as error:
        sys.exit(str(error))
