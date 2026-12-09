"""Public release fields shared by the deployment and client configuration commands."""
import ipaddress
import re


def canonical_domain(raw):
    domain = (raw or "").strip().lower()
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if (len(domain) > 253 or not re.fullmatch(rf"{label}(?:\.{label})+", domain)
            or domain.endswith((".invalid", ".localhost", ".local"))):
        raise ValueError("请填写可部署 HTTPS 的完整域名，例如 share.example.cn，仅填写主机名。")
    try:
        ipaddress.ip_address(domain)
    except ValueError:
        return domain
    raise ValueError("正式客户端需要 HTTPS 域名。")
