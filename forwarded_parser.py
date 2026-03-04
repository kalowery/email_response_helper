from __future__ import annotations

import re
from dataclasses import dataclass

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
FORWARD_MARKER_RE = re.compile(
    r"(?im)(begin forwarded message|forwarded message|^-+\s*original message\s*-+$)"
)


@dataclass
class ForwardedContext:
    detected: bool
    subject: str | None
    body: str | None
    to_recipients: list[str]
    cc_recipients: list[str]


def _extract_addresses(value: str) -> list[str]:
    return sorted({m.lower() for m in EMAIL_RE.findall(value)})


def parse_forwarded_email(body: str) -> ForwardedContext:
    marker = FORWARD_MARKER_RE.search(body)
    if marker:
        segment = body[marker.start():]
    else:
        # fallback: if body begins with forwarded-style headers
        segment = body

    lines = segment.splitlines()

    headers: dict[str, str] = {}
    body_start = None
    saw_header = False

    for idx, raw_line in enumerate(lines):
        line = raw_line.strip("\r")
        if not line.strip():
            if saw_header:
                body_start = idx + 1
                break
            continue

        if ":" in line:
            k, v = line.split(":", 1)
            key = k.strip().lower()
            if key in {"from", "to", "cc", "subject", "date"}:
                headers[key] = v.strip()
                saw_header = True
                continue

        if saw_header and raw_line.startswith((" ", "\t")):
            # continuation line for prior header (rare)
            if headers:
                last = list(headers.keys())[-1]
                headers[last] = (headers[last] + " " + line.strip()).strip()
            continue

        # If we already saw header-like lines and now hit non-header text,
        # this is likely body.
        if saw_header:
            body_start = idx
            break

    to_recipients = _extract_addresses(headers.get("to", ""))
    cc_recipients = _extract_addresses(headers.get("cc", ""))
    subject = headers.get("subject")

    if body_start is None:
        forwarded_body = None
    else:
        forwarded_body = "\n".join(lines[body_start:]).strip() or None

    detected = bool((marker is not None) or (subject and (to_recipients or cc_recipients)))

    return ForwardedContext(
        detected=detected,
        subject=subject,
        body=forwarded_body,
        to_recipients=to_recipients,
        cc_recipients=cc_recipients,
    )


HEADER_LINE_RE = re.compile(r"^\s*(from|to|cc|subject|date|sent)\s*:\s*(.*)$", re.IGNORECASE)


def _parse_thread_header_blocks(body: str) -> list[dict[str, str]]:
    lines = body.splitlines()
    out: list[dict[str, str]] = []
    i = 0
    n = len(lines)

    while i < n:
        start = i
        m = HEADER_LINE_RE.match(lines[i])
        if not m:
            i += 1
            continue

        headers: dict[str, str] = {}
        header_count = 0
        while i < n:
            raw_line = lines[i].rstrip("\r")
            m = HEADER_LINE_RE.match(raw_line)
            if m:
                key = m.group(1).lower()
                value = m.group(2).strip()
                if key in headers and value:
                    headers[key] = (headers[key] + " " + value).strip()
                else:
                    headers[key] = value
                header_count += 1
                i += 1
                continue

            if raw_line.startswith((" ", "\t")) and headers:
                last_key = list(headers.keys())[-1]
                continuation = raw_line.strip()
                if continuation:
                    headers[last_key] = (headers[last_key] + " " + continuation).strip()
                i += 1
                continue

            if not raw_line.strip():
                i += 1
                break
            break

        if header_count >= 2 and ("to" in headers or "cc" in headers):
            out.append(headers)
        else:
            i = start + 1

    return out


def extract_thread_recipients(body: str, bot_email: str | None = None) -> list[str]:
    """
    Extract recipients from thread-style header blocks (To/Cc lines only),
    while ignoring arbitrary email addresses mentioned in freeform body text.
    """
    blocks = _parse_thread_header_blocks(body)
    if not blocks:
        return []

    recipients: set[str] = set()
    # Use top-most thread headers first (most relevant to user-pasted context),
    # then merge any additional thread blocks.
    for block in blocks:
        recipients.update(_extract_addresses(block.get("to", "")))
        recipients.update(_extract_addresses(block.get("cc", "")))

    if bot_email:
        recipients.discard(bot_email.strip().lower())
    return sorted(recipients)
