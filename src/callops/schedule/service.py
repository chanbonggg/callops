"""Persist analysis candidates with verified evidence and review a specific revision."""

import json
import re
from datetime import datetime, timezone
from uuid import uuid4

from psycopg.types.json import Jsonb

from ..calls.service import CALL_TIMEZONE
from ..common import Conflict, digest, identifier


LOCAL_TIME = r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?'
OFFSET = r'(?:Z|[+-][0-9]{2}:[0-9]{2})'
SPOKEN_HOURS = dict(zip('한 두 세 네 다섯 여섯 일곱 여덟 아홉 열 열한 열두'.split(), range(1, 13)))
DATE_HINT = re.compile(
    r'(?:(?P<year>[0-9]{4})\s*년\s*)?(?P<month>[0-9]{1,2})\s*월\s*(?P<day>[0-9]{1,2})\s*일'
    r'\s*(?:(?P<weekday>[월화수목금토일])요일\s*)?(?:(?P<period>오전|오후)\s*)?'
    r'(?:(?P<iso_hour>[0-9]{1,2}):(?P<iso_minute>[0-9]{2})|'
    rf"(?P<hour>[0-9]{{1,2}}|{'|'.join(SPOKEN_HOURS)})\s*시"
    r'\s*(?:(?P<minute>[0-9]{1,2})\s*분|(?P<half>반))?)'
)


def checked_text(value, maximum, *, required=False):
    if (not isinstance(value, str) or len(value) > maximum
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError('Invalid schedule text')
    value.encode('utf-8')
    value = value.strip()
    if required and not value:
        raise ValueError('Missing title')
    return value


def event_time(value, *, local=False):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(LOCAL_TIME if local else LOCAL_TIME + OFFSET, value):
        raise ValueError('Invalid schedule time')
    if not local and value[-1] != 'Z' and int(value[-2:]) >= 60:
        raise ValueError('Invalid schedule offset')
    parsed = datetime.fromisoformat(value)
    if local:
        parsed = parsed.replace(tzinfo=CALL_TIMEZONE)
    result = parsed.astimezone(timezone.utc)
    result.astimezone(CALL_TIMEZONE)
    return result


def event_fields(title, start, end, *, local=False):
    title = checked_text(title, 160, required=True)
    start = event_time(start, local=local)
    end = event_time(end, local=local)
    if start is not None and end is not None and end <= start:
        raise ValueError('End must follow start')
    return title, start, end


def schedule_fields(form, *, local=True, required=True):
    try:
        title, start, _ = event_fields(form.get('title'), form.get('start') or None,
                                       form.get('end') or None, local=local)
        if required and start is None:
            raise ValueError('Missing schedule time')
    except (ValueError, OverflowError):
        raise Conflict('INVALID_SCHEDULE_FIELDS') from None
    return title, start


def review_status(start, confirmed):
    return 'AWAITING_APPROVAL' if start is not None and confirmed else 'NEEDS_CONFIRMATION'


def candidate_start(candidate, recording, now):
    if candidate['start_at'] is not None:
        return candidate['start_at'], False
    hint = candidate['time_hint']
    try:
        if re.fullmatch(LOCAL_TIME, hint):
            return event_time(hint, local=True), False
        match = DATE_HINT.fullmatch(hint)
        if match is None:
            return None, False
        call_time = recording['call_started_at'] if recording['call_time_trusted'] else None
        assumed_year = not (match['year'] or call_time)
        year = int(match['year']) if match['year'] else (call_time or now).astimezone(CALL_TIMEZONE).year
        hour_text = match['iso_hour'] or match['hour']
        hour = SPOKEN_HOURS[hour_text] if hour_text in SPOKEN_HOURS else int(hour_text)
        minute = 30 if match['half'] else int(match['iso_minute'] or match['minute'] or 0)
        if match['period']:
            if not 1 <= hour <= 12:
                return None, False
            hour = hour % 12 + (12 if match['period'] == '오후' else 0)
        elif match['iso_hour'] is None and 1 <= hour <= 12:
            return None, False
        local = datetime(year, int(match['month']), int(match['day']), hour, minute)
        if match['weekday'] and match['weekday'] != '월화수목금토일'[local.weekday()]:
            return None, False
        return event_time(local.isoformat(), local=True), assumed_year
    except (ValueError, OverflowError):
        return None, False


def validated_events(events, transcript):
    if (transcript['schema_version'] != 2 or not isinstance(events, list) or len(events) > 10):
        raise ValueError('Invalid schedule result')
    candidates = []
    seen = set()
    for event in events:
        if not isinstance(event, dict):
            raise ValueError('Invalid schedule candidate')
        fields = {'title', 'start', 'time_hint', 'segment_ids'}
        legacy = set(event) == fields | {'end'}
        reschedule = 'previous_start' in event
        if not legacy and (set(event) != fields | {'confirmed'} | ({'previous_start'} if reschedule else set())
                           or type(event['confirmed']) is not bool):
            raise ValueError('Invalid schedule candidate')
        ids = event['segment_ids']
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 10
                or any(type(value) is not int or not 1 <= value <= len(transcript['segments']) for value in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('Invalid evidence IDs')
        title, start, end = event_fields(event['title'], event['start'], event.get('end'))
        status = review_status(start, end is not None if legacy else event['confirmed'])
        hint = checked_text(event['time_hint'], 240)
        previous_start = event_time(event.get('previous_start'))
        key = (title, start, status, hint, tuple(sorted(ids)), reschedule, previous_start)
        if key in seen:
            continue
        seen.add(key)
        candidates.append((title, start, end, hint, ids, status, reschedule, previous_start))
    return candidates


def store_candidates(conn, job, expires_at, candidates):
    for position, (title, start, end, hint, ids, status, reschedule, previous_start) in enumerate(candidates, 1):
        conn.execute('''INSERT INTO callops.schedule_candidates
            (id,recording_id,analysis_job_id,position,title,start_at,end_at,time_hint,segment_ids,status,expires_at,
             is_reschedule,previous_start_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
            (uuid4(), job['recording_id'], job['id'], position, title, start, end, hint, ids, status, expires_at,
             reschedule, previous_start))


ACTIVE_CANDIDATES = '''SELECT c.*, f.id AS transcript_id FROM callops.schedule_candidates c
    JOIN callops.jobs j ON j.id=c.analysis_job_id AND j.recording_id=c.recording_id
    JOIN callops.artifacts f ON f.id=j.input_artifact_id AND f.recording_id=c.recording_id
    WHERE c.recording_id=%s AND c.expires_at>%s AND f.expires_at>%s AND f.available
    AND (c.revision>1 OR c.status IN ('APPROVED','REJECTED') OR NOT EXISTS (
        SELECT 1 FROM callops.jobs newer WHERE newer.recording_id=j.recording_id AND newer.stage='ANALYSIS'
        AND newer.input_artifact_id=j.input_artifact_id AND newer.pipeline_version>j.pipeline_version
        AND newer.status='SUCCEEDED'
    ))'''


def require_reviewable(recording):
    if recording['classification_status'] != 'BUSINESS_APPROVED' or recording['deletion_state'] != 'NONE':
        raise Conflict('SCHEDULE_UNAVAILABLE')


RESCHEDULE_TARGETS = '''SELECT s.id,s.title,s.start_at,s.revision
    FROM callops.schedules s JOIN callops.recordings r ON r.id=s.recording_id
    WHERE s.source='call' AND s.deleted_at IS NULL AND r.id<>%s
      AND r.classification_status='BUSINESS_APPROVED' AND r.deletion_state='NONE'
      AND lower(r.counterparty)=lower(%s)
      AND NOT EXISTS (SELECT 1 FROM callops.calendar_deliveries d
                      WHERE d.logical_item_id=s.id AND d.status='UNKNOWN')'''


def review_candidates(service, recording_id):
    with service.transaction() as conn:
        recording = service.recording(conn, recording_id)
        require_reviewable(recording)
        now = service.clock()
        rows = conn.execute(ACTIVE_CANDIDATES + ' ORDER BY j.pipeline_version DESC,c.position',
                            (recording_id, now, now)).fetchall()
        if any(row['is_reschedule'] and row['status'] in ('AWAITING_APPROVAL', 'NEEDS_CONFIRMATION') for row in rows):
            targets = conn.execute(RESCHEDULE_TARGETS + ' ORDER BY s.start_at,s.id',
                                   (recording_id, recording['counterparty'])).fetchall()
            for row in rows:
                if not row['is_reschedule']:
                    continue
                previous = row['previous_start_at']
                matches = [target for target in targets if (
                    target['start_at'] == previous if previous is not None
                    else target['title'].casefold() == row['title'].casefold()
                )]
                row.update(reschedule_targets=targets, suggested_schedule=matches[0]['id'] if len(matches) == 1 else None)
    return recording, rows


def list_schedules(service):
    with service.transaction() as conn:
        now = service.clock()
        return conn.execute('''SELECT s.id,s.source,s.title,s.start_at,s.revision,s.recording_id,r.counterparty,
                s.approved_revision,d.status AS delivery_status,d.revision AS delivery_revision,
                c.start_at AS agreement_start_at,c.recording_id AS evidence_recording_id,
                d.candidate_id AS delivery_candidate_id,f.id AS transcript_id,
                CASE WHEN f.id IS NOT NULL THEN a.candidate_id END AS candidate_id,
                CASE WHEN f.id IS NOT NULL THEN a.snapshot END AS agreement,
                COALESCE(f.id IS NOT NULL AND c.status='APPROVED' AND c.revision=s.approved_revision,false) AS sendable
            FROM callops.schedules s
            LEFT JOIN callops.recordings r ON r.id=s.recording_id
            LEFT JOIN callops.schedule_approvals a ON a.schedule_id=s.id
                AND a.candidate_id=s.approved_candidate_id AND a.revision=s.approved_revision
            LEFT JOIN callops.schedule_candidates c ON c.id=a.candidate_id
            LEFT JOIN callops.jobs j ON j.id=c.analysis_job_id
            LEFT JOIN callops.artifacts f ON f.id=j.input_artifact_id AND f.id::text=a.snapshot->>'transcript_id'
                AND f.available AND f.expires_at>%s AND c.expires_at>%s
            LEFT JOIN callops.calendar_deliveries d ON d.logical_item_id=s.id
            WHERE s.deleted_at IS NULL AND (s.source='manual' OR
                (r.classification_status='BUSINESS_APPROVED' AND r.deletion_state='NONE'))
            ORDER BY s.start_at,s.id''', (now, now)).fetchall()


def store_approval(conn, candidate, actor, now, *, reschedule=None):
    logical_id = candidate['logical_item_id']
    candidate_id, revision = candidate['id'], candidate['revision']
    title, start = candidate['title'], candidate['start_at']
    new_schedule = logical_id is None
    if new_schedule:
        logical_id = uuid4()
        conn.execute('''INSERT INTO callops.schedules (id,source,recording_id,title,start_at)
            VALUES (%s,'call',%s,%s,%s)''', (logical_id, candidate['recording_id'], title, start))
        conn.execute('UPDATE callops.schedule_candidates SET logical_item_id=%s WHERE id=%s', (logical_id, candidate_id))
    elif reschedule is not None:
        conn.execute('UPDATE callops.schedule_candidates SET logical_item_id=%s WHERE id=%s', (logical_id, candidate_id))
    if new_schedule or reschedule is not None:
        conn.execute('UPDATE callops.recordings SET output_decision_version=output_decision_version+1 WHERE id=%s',
                     (candidate['recording_id'],))
    snapshot = {'title': title, 'start_at': start.isoformat(),
                'transcript_id': str(candidate['transcript_id']), 'segment_ids': candidate['segment_ids']}
    if reschedule is not None:
        snapshot['previous_start_at'] = reschedule['start_at'].isoformat()
    checksum = digest(json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode('utf-8'))
    conn.execute('''INSERT INTO callops.schedule_approvals
        (candidate_id,revision,schedule_id,actor,approved_at,snapshot,snapshot_sha256)
        VALUES (%s,%s,%s,%s,%s,%s,%s)''', (candidate_id, revision, logical_id, actor, now, Jsonb(snapshot), checksum))
    if new_schedule:
        conn.execute('UPDATE callops.schedules SET approved_candidate_id=%s,approved_revision=%s WHERE id=%s',
                     (candidate_id, revision, logical_id))
    elif reschedule is not None:
        conn.execute('''UPDATE callops.schedules SET start_at=%s,end_at=NULL,revision=revision+1,
            approved_candidate_id=%s,approved_revision=%s,last_reschedule_recording_id=%s
            WHERE id=%s''', (start, candidate_id, revision, candidate['recording_id'], logical_id))
    else:
        # A later analysis may link to this schedule without adopting its proposal.
        conn.execute('''UPDATE callops.schedules SET title=%s,start_at=%s,end_at=NULL,
            approved_revision=%s,revision=revision+1 WHERE id=%s AND approved_candidate_id=%s AND deleted_at IS NULL''',
                     (title, start, revision, logical_id, candidate_id))
    return logical_id


def reschedule_target(conn, recording, value):
    schedule, _, revision = (value or '').partition(':')
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', schedule) or not re.fullmatch(
        r'[1-9][0-9]{0,18}', revision
    ):
        raise Conflict('RESCHEDULE_TARGET_REQUIRED')
    target = conn.execute(RESCHEDULE_TARGETS + ' AND s.id=%s FOR UPDATE OF s',
                          (recording['id'], recording['counterparty'], identifier(schedule))).fetchone()
    if target is None or target['revision'] != int(revision):
        raise Conflict('STALE_RESCHEDULE_TARGET')
    return target


def change_candidate(service, recording_id, candidate_id, actor, form):
    action = form.get('action')
    revision = form.get('revision', '')
    if action not in ('edit', 'approve', 'reject', 'reopen') or not re.fullmatch(r'[1-9][0-9]{0,9}', revision):
        raise Conflict('INVALID_SCHEDULE_ACTION')
    submitted_fields = action == 'approve' and ('title' in form or 'start' in form or 'end' in form)
    with service.transaction() as conn:
        recording = service.recording(conn, recording_id)
        require_reviewable(recording)
        now = service.clock()
        candidate = conn.execute(ACTIVE_CANDIDATES + ' AND c.id=%s FOR UPDATE OF c',
                                 (recording_id, now, now, candidate_id)).fetchone()
        if candidate is None:
            raise Conflict('SCHEDULE_UNAVAILABLE')
        if candidate['revision'] != int(revision):
            raise Conflict('STALE_SCHEDULE_CANDIDATE')
        status = candidate['status']
        if action == 'edit':
            if status != form.get('status'):
                raise Conflict('STALE_SCHEDULE_CANDIDATE')
            if status == 'REJECTED' or (candidate['is_reschedule'] and status == 'APPROVED'):
                raise Conflict('SCHEDULE_ALREADY_DECIDED')
            title, start = schedule_fields(form, required=False)
            if ((title, start) != (candidate['title'], candidate['start_at'])
                    or (status == 'NEEDS_CONFIRMATION' and start is not None)):
                conn.execute('''UPDATE callops.schedule_candidates SET title=%s,start_at=%s,end_at=NULL,status=%s,
                    revision=revision+1,decided_at=NULL,decided_by=NULL WHERE id=%s''',
                    (title, start, review_status(start, True), candidate_id))
            return

        if action == 'reopen':
            if status != 'REJECTED':
                raise Conflict('SCHEDULE_ALREADY_DECIDED')
            conn.execute('''UPDATE callops.schedule_candidates SET status='NEEDS_CONFIRMATION',
                revision=revision+1,decided_at=NULL,decided_by=NULL WHERE id=%s''', (candidate_id,))
            return

        target = 'APPROVED' if action == 'approve' else 'REJECTED'
        if submitted_fields:
            fields = {'title': candidate['title'], 'start': form.get('start')} if candidate['is_reschedule'] else form
            title, start = schedule_fields(fields)
        if status == target:
            if candidate['is_reschedule'] and target == 'APPROVED':
                if (form.get('schedule_target', '').partition(':')[0] != str(candidate['logical_item_id'])
                        or (submitted_fields and start != candidate['start_at'])):
                    raise Conflict('STALE_RESCHEDULE_TARGET')
            elif submitted_fields and (title, start) != (candidate['title'], candidate['start_at']):
                raise Conflict('STALE_SCHEDULE_CANDIDATE')
            return
        if status in ('APPROVED', 'REJECTED'):
            raise Conflict('SCHEDULE_ALREADY_DECIDED')
        logical_id = candidate['logical_item_id']
        if target == 'APPROVED':
            reschedule = None
            if candidate['is_reschedule']:
                reschedule = reschedule_target(conn, recording, form.get('schedule_target'))
                candidate['logical_item_id'] = reschedule['id']
            if not submitted_fields and status != 'AWAITING_APPROVAL':
                raise Conflict('SCHEDULE_TIMES_REQUIRED')
            if not submitted_fields:
                title, start = candidate['title'], candidate['start_at']
            if reschedule is not None:
                title = reschedule['title']
            if start <= now and form.get('confirm_past') != 'yes':
                raise Conflict('PAST_SCHEDULE_CONFIRMATION')
            artifact = conn.execute('SELECT * FROM callops.artifacts WHERE id=%s', (candidate['transcript_id'],)).fetchone()
            service.read_transcript_artifact(artifact, recording['duration_seconds'])
            now = service.clock()
            if min(artifact['expires_at'], candidate['expires_at']) <= now:
                raise Conflict('SCHEDULE_UNAVAILABLE')
            if start <= now and form.get('confirm_past') != 'yes':
                raise Conflict('PAST_SCHEDULE_CONFIRMATION')
            if (submitted_fields or reschedule is not None) and (title, start) != (candidate['title'], candidate['start_at']):
                conn.execute('''UPDATE callops.schedule_candidates SET title=%s,start_at=%s,end_at=NULL
                    WHERE id=%s''', (title, start, candidate_id))
                candidate.update(title=title, start_at=start)
            logical_id = store_approval(conn, candidate, actor, now, reschedule=reschedule)
        conn.execute('''UPDATE callops.schedule_candidates SET status=%s,logical_item_id=%s,decided_by=%s,decided_at=%s
            WHERE id=%s''', (target, logical_id, actor, now, candidate_id))
