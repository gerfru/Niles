# SPDX-License-Identifier: AGPL-3.0-only
"""CardDAV contact sync to PostgreSQL."""

import logging
import re

import defusedxml.ElementTree as ET
import httpx

from niles.contact_store import ContactStore
from niles.http_retry import retry_http
from niles.network import is_private_host

logger = logging.getLogger(__name__)

# PROPFIND body to list vCard resources
_PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?><D:propfind xmlns:D="DAV:"><D:prop><D:resourcetype/></D:prop></D:propfind>'
)


class CardDAVSync:
    """Syncs contacts from a CardDAV server to PostgreSQL."""

    def __init__(
        self,
        contacts: ContactStore,
        *,
        carddav_url: str,
        auth: tuple[str, str],
        user_id: int | None = None,
        source_id: int | None = None,
        client: httpx.AsyncClient,
    ):
        self._contacts = contacts
        self.carddav_url = carddav_url
        self.auth = auth
        self.user_id = user_id
        self.source_id = source_id
        # Base URL for fetching individual vCards (scheme + host)
        match = re.match(r"https?://[^/]+", carddav_url)
        self._base_url = match.group(0) if match else ""
        self._client = client

    async def test_connection(self) -> tuple[bool, str]:
        """Test CardDAV connection with current credentials. Returns (ok, message)."""
        if not self.carddav_url:
            return False, "Keine CardDAV URL konfiguriert."
        try:
            vcf_urls = await self._propfind()
            return True, f"{len(vcf_urls)} Kontakte gefunden."
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                return False, "Authentifizierung fehlgeschlagen (401)."
            return False, f"Server-Fehler: HTTP {exc.response.status_code}"
        except ValueError, ET.ParseError:
            return False, "Ungültige oder unvollständige CardDAV-Antwort."
        except (httpx.HTTPError, OSError) as exc:
            return False, f"Verbindung fehlgeschlagen: {exc}"

    async def sync_contacts(self) -> int:
        """Run a full CardDAV sync. Returns number of synced contacts."""
        if not self.carddav_url:
            raise ValueError("Keine CardDAV URL konfiguriert.")

        logger.info("Starting CardDAV contact sync...")

        vcf_urls = await self._propfind()

        if not vcf_urls:
            logger.warning("No vCard URLs found")
            return 0

        logger.info("Found %d vCard URLs", len(vcf_urls))

        count = unnamed = 0
        for url in vcf_urls:
            try:
                vcard_text = await self._fetch_vcard(url)
                if not vcard_text:
                    continue
                contact = self._parse_vcard(vcard_text, url)
                if not contact:
                    unnamed += 1
                    continue

                await self._contacts.upsert_with_phones(contact, user_id=self.user_id, source_id=self.source_id)
                count += 1
            except Exception as exc:
                logger.warning("CardDAV contact sync failed: %s", type(exc).__name__)

        if count != len(vcf_urls):
            raise ValueError(f"CardDAV: {count} von {len(vcf_urls)} Kontakten synchronisiert. Ohne Namen: {unnamed}.")
        logger.info("Synced %d contacts", count)
        return count

    @retry_http
    async def _propfind(self) -> list[str]:
        """Send PROPFIND request and extract .vcf URLs from response."""
        url = self.carddav_url
        if not url.endswith("/"):
            url += "/"
        response = await self._client.request(
            "PROPFIND",
            url,
            content=_PROPFIND_BODY,
            headers={
                "Depth": "1",
                "Content-Type": "application/xml; charset=utf-8",
            },
            auth=self.auth,
            follow_redirects=True,
            timeout=30,
        )
        response.raise_for_status()

        root = ET.fromstring(response.text)
        if root.tag != "{DAV:}multistatus":
            raise ValueError("Ungültige CardDAV-Antwort.")
        urls = []
        for item in root.findall("{DAV:}response"):
            href = item.findtext("{DAV:}href", "").strip()
            if not href or any(not re.match(r"^HTTP/\S+ 2\d\d\b", s.text or "") for s in item.iter("{DAV:}status")):
                raise ValueError("Unvollständige CardDAV-Antwort.")
            if href.lower().endswith(".vcf"):
                urls.append(href)
        return urls

    @retry_http
    async def _fetch_vcard(self, url: str) -> str | None:
        """Fetch a single vCard by URL."""
        full_url = self._base_url + url if not url.startswith("http") else url

        try:
            hostname = full_url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0]
        except IndexError:
            logger.warning("SSRF blocked in _fetch_vcard: malformed URL %s", full_url)
            return None
        if is_private_host(hostname):
            logger.warning("SSRF blocked in _fetch_vcard: private host %s", hostname)
            return None

        response = await self._client.get(
            full_url,
            auth=self.auth,
            timeout=30,
        )
        response.raise_for_status()

        text = response.text
        if "BEGIN:VCARD" not in text:
            return None
        return text

    def _parse_vcard(self, vcard_text: str, url: str) -> dict | None:
        """Parse vCard text into a contact dict. Returns None if invalid."""
        lines = re.sub(r"\r?\n[ \t]", "", vcard_text).splitlines()
        organization = ""
        contact: dict = {
            "full_name": "",
            "first_name": "",
            "last_name": "",
            "phones": [],  # list of (type, number)
            "email": "",
            "cardav_uid": "",
            "cardav_url": url,
        }

        for raw_line in lines:
            line = raw_line.strip()

            field, separator, value = line.partition(":")
            prop = field.split(";", 1)[0].rsplit(".", 1)[-1].upper()
            if not separator:
                continue
            if prop == "FN":
                contact["full_name"] = value.strip()

            elif prop == "N":
                parts = value.split(";")
                contact["last_name"] = (parts[0] if parts else "").strip()
                contact["first_name"] = (parts[1] if len(parts) > 1 else "").strip()

            elif prop == "ORG":
                organization = (
                    re.split(r"(?<!\\);", value, maxsplit=1)[0].strip().replace(r"\;", ";").replace(r"\,", ",")
                )

            elif line.startswith("TEL"):
                tel_match = re.match(r"TEL[^:]*:(.+)", line)
                if tel_match:
                    number = tel_match.group(1).strip()
                    type_match = re.search(r"TYPE=([^;:]+)", line, re.IGNORECASE)
                    tel_type = type_match.group(1).upper() if type_match else "OTHER"
                    if tel_type in ("CELL", "MOBILE"):
                        contact["phones"].append(("mobile", number))
                    elif tel_type == "WORK":
                        contact["phones"].append(("work", number))
                    elif tel_type in ("HOME", "VOICE"):
                        contact["phones"].append(("home", number))
                    else:
                        contact["phones"].append(("other", number))

            elif line.startswith("EMAIL"):
                email_match = re.match(r"EMAIL[^:]*:(.+)", line)
                if email_match:
                    contact["email"] = contact["email"] or email_match.group(1).strip()

            elif line.startswith("UID:"):
                contact["cardav_uid"] = line[4:].strip()

        # Fallback UID from URL
        if not contact["cardav_uid"]:
            contact["cardav_uid"] = url.rsplit("/", 1)[-1].replace(".vcf", "")

        if not contact["full_name"]:
            contact["full_name"] = f"{contact['first_name']} {contact['last_name']}".strip() or organization

        return contact if contact["full_name"] else None
