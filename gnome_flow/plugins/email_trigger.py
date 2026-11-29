import imaplib
import ssl
import socket
import threading
import email
from email.header import decode_header
from concurrent.futures import ThreadPoolExecutor

import gi
gi.require_version("Goa", "1.0")
from gi.repository import Goa, GLib

MODE = "trigger"
CATEGORY = "web"
CATEGORY_TITLE = "Web & Email"
CATEGORY_ICON = "mail-unread-symbolic"
TYPE = "email_received"
LABEL = "Email Received"
DESCRIPTION = "Triggers when a new unread email arrives in a GNOME Online Account."

TIMEOUT_SECONDS = 8

SCHEMA = [
    {
        "key": "account",
        "type": "entry",
        "title": "Account Email (optional, e.g. user@gmail.com)",
        "default": "",
    },
    {
        "key": "sender",
        "type": "entry",
        "title": "Sender Contains (optional)",
        "default": "",
    },
    {
        "key": "subject",
        "type": "entry",
        "title": "Subject Contains (optional)",
        "default": "",
    },
    {
        "key": "interval",
        "type": "int",
        "title": "Check Interval (seconds)",
        "min": 15,
        "max": 3600,
        "step": 15,
        "default": 60,
    },
]


def format_subtitle(params: dict) -> str:
    parts = []
    if s := (params.get("sender") or "").strip():
        parts.append(f"from '{s}'")
    if sub := (params.get("subject") or "").strip():
        parts.append(f"subject '{sub}'")
    if acc := (params.get("account") or "").strip():
        parts.append(f"in {acc}")
    return f"New email ({', '.join(parts)})" if parts else "Any new email"


def _decode_mime_header(raw_val: str) -> str:
    if not raw_val:
        return ""
    chunks = []
    for part, charset in decode_header(raw_val):
        if isinstance(part, bytes):
            chunks.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            chunks.append(part)
    return "".join(chunks).strip()


def _quick_close(client):
    try:
        if client and client.sock:
            client.sock.shutdown(socket.SHUT_RDWR)
            client.sock.close()
    except Exception:
        pass


def _connect_imap(host: str, port: int, use_ssl: bool):
    if use_ssl:
        ctx = ssl.create_default_context()
        return imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=TIMEOUT_SECONDS)
    client = imaplib.IMAP4(host, port, timeout=TIMEOUT_SECONDS)
    try:
        ctx = ssl.create_default_context()
        client.starttls(ssl_context=ctx)
    except Exception:
        pass
    return client


def _fetch_unseen_headers(client, known_uids: set[str]) -> list[dict]:
    """Csak az új UNSEEN levelek fejlécét kéri le PEEK módban (nem jelöli olvasottnak)."""
    new_messages = []
    status, _ = client.select("INBOX", readonly=True)
    if status != "OK":
        return new_messages

    status, data = client.uid("search", None, "UNSEEN")
    if status != "OK" or not data or not data[0]:
        return new_messages

    uids = data[0].decode("utf-8").split()
    current_set = set(uids)

    # Ha most fut először, csak rögzítjük az aktuális olvasatlanokat
    if not known_uids and "__initialized__" not in known_uids:
        known_uids.add("__initialized__")
        known_uids.update(current_set)
        return new_messages

    fresh_uids = [u for u in uids if u not in known_uids]
    known_uids.update(current_set)

    for uid in fresh_uids:
        st, msg_data = client.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
        if st != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
            continue
        msg = email.message_from_bytes(msg_data[0][1])
        new_messages.append({
            "uid": uid,
            "sender": _decode_mime_header(msg.get("From", "")),
            "subject": _decode_mime_header(msg.get("Subject", "")),
        })

    return new_messages


def _check_single_account(acc, account_filter: str, uid_cache: dict[str, set[str]]) -> list[dict]:
    account = acc.get_account()
    if not account or account.props.mail_disabled:
        return []

    user_id = account.props.presentation_identity or ""
    if account_filter and account_filter not in user_id.lower():
        return []

    provider = account.props.provider_type
    oauth2 = acc.get_oauth2_based()
    passwd_based = acc.get_password_based()
    mail_props = acc.get_mail()

    acc_key = account.props.id
    known_uids = uid_cache.setdefault(acc_key, set())
    client = None

    try:
        if provider == "google" and oauth2:
            token = oauth2.call_get_access_token_sync(None)[0]
            client = _connect_imap("imap.gmail.com", 993, True)
            auth_str = f"user={user_id}\1auth=Bearer {token}\1\1"
            client.authenticate("XOAUTH2", lambda _: auth_str.encode("utf-8"))
            items = _fetch_unseen_headers(client, known_uids)

        elif mail_props and passwd_based:
            imap_host = mail_props.props.imap_host
            imap_user = mail_props.props.imap_user_name or user_id
            use_ssl = mail_props.props.imap_use_ssl
            imap_port = 993 if use_ssl else 143
            password = passwd_based.call_get_password_sync("imap-password", None)
            if not (password and imap_host):
                return []
            client = _connect_imap(imap_host, imap_port, use_ssl)
            client.login(imap_user, password)
            items = _fetch_unseen_headers(client, known_uids)
        else:
            return []

        for item in items:
            item["account"] = user_id
        return items
    except Exception:
        return []
    finally:
        _quick_close(client)


def start_watch(trigger, fire_callback):
    acc_filter = (trigger.params.get("account") or "").strip().lower()
    sender_filter = (trigger.params.get("sender") or "").strip().lower()
    subject_filter = (trigger.params.get("subject") or "").strip().lower()
    interval = max(15, int(trigger.params.get("interval", 60)))

    stop_event = threading.Event()
    uid_cache: dict[str, set[str]] = {}

    def _poll_worker():
        while not stop_event.is_set():
            try:
                client = Goa.Client.new_sync(None)
                accounts = client.get_accounts()
                with ThreadPoolExecutor(max_workers=4) as pool:
                    futures = [
                        pool.submit(_check_single_account, acc, acc_filter, uid_cache)
                        for acc in accounts
                    ]
                    for fut in futures:
                        for mail in fut.result():
                            if sender_filter and sender_filter not in mail["sender"].lower():
                                continue
                            if subject_filter and subject_filter not in mail["subject"].lower():
                                continue

                            ctx = f"{mail['sender']} — {mail['subject']}".strip(" —")
                            GLib.idle_add(lambda c=ctx: (fire_callback(context=c), False)[1])
            except Exception:
                pass

            stop_event.wait(interval)

    thread = threading.Thread(target=_poll_worker, daemon=True)
    thread.start()

    def stop_watch():
        stop_event.set()

    return stop_watch