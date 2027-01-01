"""RSS, Atom and the feeds that are JSON, all as the same few fields."""
import datetime
import email.utils
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as xml


def _name(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _said(text):
    """Without the scripts and styles in it. (One step on at a time: it can be made to be slow.)"""
    out, at, low = [], 0, text.lower()
    while m := re.compile(r"<(script|style)\b").search(low, at):
        out.append(text[at:m.start()])
        end = low.find(f"</{m.group(1)}", m.end())
        if end < 0:
            return " ".join(out)
        at = end + 2 + len(m.group(1)) + 1
    return " ".join([*out, text[at:]])


def _plain(text, most=400):
    if not text:
        return ""
    text = html.unescape(re.sub(r"<[^<>]+>", " ", _said(text[:60000])))
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


def _date(text):
    text = (text or "").strip()
    if not text:
        return None
    for read in (email.utils.parsedate_to_datetime, lambda t: datetime.datetime.fromisoformat(t.replace("Z", "+00:00"))):
        try:
            d = read(text)
            if d.tzinfo is None:
                d = d.replace(tzinfo=datetime.timezone.utc)
            return d.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        except (ValueError, TypeError, IndexError):
            continue
    return None


def _field(item, name):
    value = item.get(name)
    if value is not None and not isinstance(value, str):
        raise ValueError("that feed cannot be read")
    return value


def parse(data, url=""):
    if data.lstrip()[:1] == b"{":
        j = json.loads(data)
        if not isinstance(j.get("items"), list):
            raise ValueError("that feed cannot be read")
        title, items = _field(j, "title") or "", []
        for i in j["items"][:100]:
            if not isinstance(i, dict):
                raise ValueError("that feed cannot be read")
            summary = _field(i, "summary") or _field(i, "content_text")
            items.append({"title": _plain(_field(i, "title") or summary, 200), "link": _field(i, "url") or _field(i, "external_url") or "",
                          "date": _date(_field(i, "date_published")), "summary": _plain(summary or _field(i, "content_html")),
                          "image": _field(i, "image") or _field(i, "banner_image"), "source": title})
        return {"title": title, "items": items}
    try:
        root = xml.fromstring(data)
    except xml.ParseError:
        if re.search(rb"(?i)<html|<!doctype html", data[:2000]):
            raise ValueError("that is a web page, not a feed") from None
        raise ValueError("that feed cannot be read") from None
    title, items = "", []
    for e in root.iter():
        name = _name(e.tag)
        if name == "title" and not title:
            title = _plain(e.text, 120)
        if name not in ("item", "entry"):
            continue
        item = {"title": "", "link": "", "date": None, "summary": "", "image": None, "source": ""}
        body = ""
        for c in e.iter():
            n, text = _name(c.tag), c.text or ""
            if c is e:
                continue
            if n == "title" and not item["title"]:
                item["title"] = _plain("".join(c.itertext()), 300)
            elif n == "link" and not item["link"]:
                if c.get("rel", "alternate") == "alternate":
                    item["link"] = (c.get("href") or text).strip()
            elif n in ("pubdate", "published", "updated", "date") and not item["date"]:
                item["date"] = _date(text)
            elif n in ("description", "summary", "encoded", "content") and not c.get("url"):
                body = body or "".join(c.itertext())
            elif n == "source" and not item["source"]:
                item["source"] = _plain("".join(c.itertext()), 80)
            if n in ("thumbnail", "enclosure", "content") and c.get("url") and not item["image"]:
                kind = c.get("type") or c.get("medium") or "image"
                if kind.startswith("image") or n == "thumbnail":
                    item["image"] = c.get("url")
        if not item["image"]:
            found = re.search(r'<img\b[^<>]*?\ssrc="(https?://[^"<>]+)"', html.unescape(body[:60000]))
            item["image"] = found.group(1) if found else None
        item["summary"] = _plain(body)
        item["link"] = urllib.parse.urljoin(url, item["link"]) if item["link"] else ""
        item["source"] = item["source"] or title
        items.append(item)
        if len(items) >= 100:
            break
    return {"title": title, "items": items}
