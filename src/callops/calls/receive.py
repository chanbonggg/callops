"""Import completed names from the atomic SFTP upload directory."""

import hashlib
import re
import stat
from datetime import timedelta
from uuid import uuid4

from ..common import Conflict


AUDIO_EXTENSIONS = {'.wav', '.m4a', '.mp3', '.amr'}
RECEIVED_NAME = re.compile(r'sftp-[0-9a-f]{32}\.(?:wav|m4a|mp3|amr)\Z')
REJECTED_TRANSFER = {'INVALID_AUDIO', 'UNSUPPORTED_AUDIO_FORMAT', 'TRANSFER_INCOMPLETE'}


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
                    path.rename(inbox / f'sftp-{uuid4().hex}{extension}')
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

    for name in sorted(set(names) - known):
        path = service.safe_path('sync-inbox', name)
        try:
            with path.open('rb') as audio:
                size = path.stat().st_size
                checksum = hashlib.file_digest(audio, 'sha256').hexdigest() if 0 < size <= service.MAX_AUDIO else '0' * 64
            service.ingest(name, checksum)
        except FileNotFoundError:
            continue
        except Conflict as error:
            if str(error) not in REJECTED_TRANSFER:
                raise
            rejected += 1
        else:
            accepted += 1
    return accepted, rejected
