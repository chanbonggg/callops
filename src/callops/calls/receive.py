"""Import completed names from the atomic SFTP upload directory."""

import hashlib
import re
import stat
from datetime import datetime, timedelta
from uuid import uuid4

from ..common import Conflict
from .service import counterparty_name, parse_call_time


AUDIO_EXTENSIONS = {'.wav', '.m4a', '.mp3', '.amr'}
RECEIVED_NAME = re.compile(r'sftp-[0-9a-f]{32}\.(?:wav|m4a|mp3|amr)\Z')
GALAXY_STEM = re.compile(r'(.+)[_ ]([0-9]{6}(?:[0-9]{2})?_[0-9]{6})\Z')
PHONE_NUMBER = re.compile(r'\+?[0-9]{9,15}|0[0-9]{1,2}[- ][0-9]{3,4}[- ][0-9]{4}')
COUNTERPARTY_SUFFIX = '.counterparty'
REJECTED_TRANSFER = {'INVALID_AUDIO', 'UNSUPPORTED_AUDIO_FORMAT', 'TRANSFER_INCOMPLETE'}


def galaxy_metadata(stem):
    if not stem.startswith('통화 '):
        return None, None
    match = GALAXY_STEM.fullmatch(stem.removeprefix('통화 ').removeprefix('녹음 '))
    if match is None:
        return None, None
    value, stamp = match.groups()
    value = value.strip()
    stamp_format = '%Y%m%d_%H%M%S' if len(stamp) == 15 else '%y%m%d_%H%M%S'
    try:
        local = datetime.strptime(stamp, stamp_format)
        if local.strftime(stamp_format) != stamp:
            return None, None
    except ValueError:
        return None, None
    try:
        if (not value.isprintable() or any(char in value for char in '/\\:')
                or value in {'발신번호 표시제한', '발신번호표시제한'}):
            return None, local
        if PHONE_NUMBER.fullmatch(value) or any(char.isalpha() for char in value):
            return counterparty_name(value), local
    except Conflict:
        pass
    return None, local


def receive_completed(service):
    drop = service.safe_path('sftp-drop')
    inbox = service.safe_path('sync-inbox')
    accepted, rejected = 0, 0

    # Do not move anything before confirming the app database is available.
    with service.transaction() as conn:
        now = service.clock()
        stale_before = (now - timedelta(hours=24)).timestamp()
        # Give the client time to finish applying attributes after its final rename.
        ready_before = (now - timedelta(seconds=10)).timestamp()
        for path in drop.iterdir():
            try:
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    continue
                if path.name.startswith('.sftpgo-upload') or path.name.endswith('.tacitpart'):
                    if info.st_ctime < stale_before:
                        path.unlink(missing_ok=True)
                    continue
                extension = path.suffix.lower()
                if (not path.name.startswith('.') and extension in AUDIO_EXTENSIONS
                        and info.st_ctime <= ready_before):
                    name = f'sftp-{uuid4().hex}{extension}'
                    counterparty, local = galaxy_metadata(path.stem)
                    if counterparty or local:
                        # Retain derived values if ingestion must resume after the rename.
                        with (inbox / (name + COUNTERPARTY_SUFFIX)).open('x', encoding='utf-8') as metadata:
                            metadata.write(counterparty or '')
                            if local:
                                metadata.write('\n' + local.isoformat(timespec='seconds'))
                    path.rename(inbox / name)
            except FileNotFoundError:
                # The SFTP client may have just published or discarded a temp name.
                continue

        names = [path.name for path in inbox.iterdir() if RECEIVED_NAME.fullmatch(path.name)]
        recorded = conn.execute("""
            SELECT source_name FROM callops.receipts WHERE source_name=ANY(%s)
            UNION
            SELECT source_name FROM callops.rejected_receipts WHERE source_name=ANY(%s)
            """, (names, names)).fetchall()
        known = {row['source_name'] for row in recorded}
        pending = set(names) - known
        for metadata in inbox.glob('sftp-*' + COUNTERPARTY_SUFFIX):
            name = metadata.name.removesuffix(COUNTERPARTY_SUFFIX)
            if RECEIVED_NAME.fullmatch(name) and name not in pending:
                metadata.unlink(missing_ok=True)

    for name in sorted(pending):
        path = service.safe_path('sync-inbox', name)
        metadata = service.safe_path('sync-inbox', name + COUNTERPARTY_SUFFIX)
        try:
            try:
                party, _, timestamp = metadata.read_text(encoding='utf-8').partition('\n')
                counterparty, started = counterparty_name(party), parse_call_time(timestamp)
            except (FileNotFoundError, UnicodeError, Conflict):
                counterparty, started = None, None
            with path.open('rb') as audio:
                size = path.stat().st_size
                checksum = hashlib.file_digest(audio, 'sha256').hexdigest() if 0 < size <= service.MAX_AUDIO else '0' * 64
            service.ingest(name, checksum, counterparty=counterparty, galaxy_started_at=started)
        except FileNotFoundError:
            continue
        except Conflict as error:
            if str(error) not in REJECTED_TRANSFER:
                raise
            rejected += 1
        else:
            accepted += 1
        metadata.unlink(missing_ok=True)
    return accepted, rejected
