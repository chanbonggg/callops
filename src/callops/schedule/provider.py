"""Calendar provider interface and the PostgreSQL-backed mock provider.

Provider calls are network-shaped: callers must never hold ``Service.transaction()``
while calling them. The mock provider opens its own short transactions to match.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Protocol

from ..common import digest


class ProviderError(Exception):
    """Base class for provider failures. Messages must not carry event content."""


class ProviderAuthError(ProviderError):
    pass


class ProviderAlreadyExists(ProviderError):
    pass


class ProviderPreconditionFailed(ProviderError):
    pass


class ProviderNotFound(ProviderError):
    pass


class ProviderUnavailable(ProviderError):
    pass


class ProviderTimeout(ProviderError):
    pass


class ProviderNotOwned(ProviderError):
    pass


@dataclass(frozen=True)
class EventFields:
    """The only event content CallOps sends: no description, attendees or location."""
    title: str
    start_at: object
    end_at: object


@dataclass(frozen=True)
class RemoteEvent:
    event_id: str
    etag: str
    version: int
    fields: Optional[EventFields]
    deleted: bool = False


class CalendarProvider(Protocol):
    def create_event(self, event_id, fields, *, payload_sha256=None) -> RemoteEvent: ...
    def update_event(self, event_id, fields, etag) -> RemoteEvent: ...
    def delete_event(self, event_id, etag) -> RemoteEvent: ...
    def get_event(self, event_id) -> RemoteEvent: ...
    def list_events(self, start_at, end_at) -> list: ...


def event_payload(title, start, end):
    if title is None:
        return None
    return {'title': title, 'start_at': start.isoformat(), 'end_at': end.isoformat()}


def payload_digest(payload):
    return digest(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode('utf-8'))


class MockCalendarProvider:
    """Treats ``mock_calendar_events`` as the remote calendar; the row version is the etag."""

    def __init__(self, service):
        self.service = service
        self.faults = {}

    def inject(self, operation, error):
        """Make the next call of ``operation`` raise ``error`` (test seam)."""
        self.faults[operation] = error

    def _fault(self, operation):
        error = self.faults.pop(operation, None)
        if error is not None:
            raise error

    @staticmethod
    def _event(row):
        fields = None if row['title'] is None else EventFields(row['title'], row['start_at'], row['end_at'])
        return RemoteEvent(str(row['event_id']), str(row['version']), row['version'], fields, row['deleted'])

    def _locked(self, conn, event_id):
        row = conn.execute('SELECT * FROM callops.mock_calendar_events WHERE event_id=%s FOR UPDATE',
                           (event_id,)).fetchone()
        if row is None:
            raise ProviderNotFound('event not found')
        return row

    def create_event(self, event_id, fields, *, payload_sha256=None):
        self._fault('create')
        values = (fields.title, fields.start_at, fields.end_at)
        with self.service.transaction() as conn:
            if conn.execute('SELECT 1 FROM callops.mock_calendar_events WHERE event_id=%s', (event_id,)).fetchone():
                raise ProviderAlreadyExists('event exists')
            row = conn.execute('''INSERT INTO callops.mock_calendar_events
                (event_id,payload_sha256,title,start_at,end_at,etag,fetched_at) VALUES (%s,%s,%s,%s,%s,'1',%s)
                RETURNING *''', (event_id, payload_sha256 or payload_digest({'title': fields.title}), *values,
                                 self.service.clock())).fetchone()
        return self._event(row)

    def _write(self, conn, event_id, fields):
        values = (fields.title, fields.start_at, fields.end_at) if fields else (None, None, None)
        checksum = payload_digest(event_payload(*values))
        return conn.execute('''UPDATE callops.mock_calendar_events SET title=%s,start_at=%s,end_at=%s,deleted=%s,
            version=version+1,payload_sha256=%s,etag=(version+1)::text,fetched_at=%s WHERE event_id=%s RETURNING *''',
                            (*values, fields is None, checksum, self.service.clock(), event_id)).fetchone()

    def _guarded(self, event_id, etag, fields):
        with self.service.transaction() as conn:
            row = self._locked(conn, event_id)
            if row['deleted']:
                raise ProviderNotFound('event deleted')
            if str(row['version']) != etag:
                raise ProviderPreconditionFailed('etag mismatch')
            return self._event(self._write(conn, event_id, fields))

    def update_event(self, event_id, fields, etag):
        self._fault('update')
        return self._guarded(event_id, etag, fields)

    def delete_event(self, event_id, etag):
        self._fault('delete')
        return self._guarded(event_id, etag, None)

    def get_event(self, event_id):
        self._fault('get')
        with self.service.transaction() as conn:
            return self._event(self._locked(conn, event_id))

    def list_events(self, start_at: datetime, end_at: datetime):
        self._fault('list')
        with self.service.transaction() as conn:
            rows = conn.execute('''SELECT * FROM callops.mock_calendar_events WHERE NOT deleted AND start_at<%s
                AND end_at>%s ORDER BY start_at,event_id''', (end_at, start_at)).fetchall()
        return [self._event(row) for row in rows]


def provider_for(service):
    provider = getattr(service, 'calendar_provider', None)
    if provider is None:
        provider = service.calendar_provider = MockCalendarProvider(service)
    return provider
