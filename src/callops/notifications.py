"""CallOps-owned delivery state for status-only notifications."""

from datetime import timedelta
from uuid import UUID, uuid4

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route


def routes(service):
    def claim(request):
        now = service.clock()
        delivery_id, attempt_id = uuid4(), uuid4()
        with service.transaction() as conn:
            # A disconnected sender may have published before losing its report.
            conn.execute("""
                UPDATE callops.notification_deliveries SET status='UNKNOWN'
                WHERE status='CLAIMED' AND retry_at<=%s
                """, (now,))
            delivery = conn.execute("""
                WITH eligible AS (
                    SELECT id AS recording_id, 'CLASSIFICATION_PENDING' AS kind, received_at
                    FROM callops.recordings
                    WHERE classification_status IN ('PENDING', 'DEFERRED')
                        AND deletion_state='NONE' AND expires_at>%(now)s
                    UNION ALL
                    SELECT r.id, 'REVIEW_READY', r.received_at
                    FROM callops.recordings r
                    WHERE r.classification_status='BUSINESS_APPROVED' AND r.deletion_state='NONE'
                        AND EXISTS (
                            SELECT 1 FROM callops.jobs j
                            JOIN callops.attempts a ON a.id=j.active_attempt
                            JOIN callops.artifacts result ON result.id=a.result_artifact_id
                            JOIN callops.artifacts source ON source.id=j.input_artifact_id
                            WHERE j.recording_id=r.id AND j.stage='ANALYSIS' AND j.status='SUCCEEDED'
                                AND result.available AND result.expires_at>%(now)s
                                AND source.available AND source.expires_at>%(now)s
                        )
                ), next AS (
                    SELECT e.recording_id, e.kind
                    FROM eligible e LEFT JOIN callops.notification_deliveries d
                        ON d.recording_id=e.recording_id AND d.kind=e.kind
                    WHERE d.id IS NULL OR (d.retry_at<=%(now)s AND (
                        (d.status='FAILED' AND d.attempts<3)
                        OR (d.status='SENT' AND d.kind='CLASSIFICATION_PENDING' AND d.sent_count<3)
                    ))
                    ORDER BY e.received_at, e.recording_id, e.kind LIMIT 1
                )
                INSERT INTO callops.notification_deliveries AS current
                    (id, recording_id, kind, attempt_id, attempts, sent_count, retry_at, status)
                SELECT %(id)s, recording_id, kind, %(attempt)s, 1, 0, %(deadline)s, 'CLAIMED' FROM next
                ON CONFLICT (recording_id, kind) DO UPDATE SET
                    attempt_id=EXCLUDED.attempt_id, retry_at=EXCLUDED.retry_at, status='CLAIMED',
                    attempts=CASE WHEN current.status='SENT' THEN 1 ELSE current.attempts+1 END
                WHERE current.retry_at<=%(now)s AND (
                    (current.status='FAILED' AND current.attempts<3)
                    OR (current.status='SENT' AND current.kind='CLASSIFICATION_PENDING' AND current.sent_count<3)
                )
                RETURNING id, attempt_id, kind
                """, {'now': now, 'deadline': now + timedelta(minutes=2), 'id': delivery_id, 'attempt': attempt_id}).fetchone()
        if delivery is None:
            return JSONResponse({'notification': None})
        return JSONResponse({'notification': {
            'id': str(delivery['id']), 'attempt_id': str(delivery['attempt_id']),
            'status': delivery['kind'], 'review_path': f"/notification-review/{delivery['id']}",
        }})

    async def report(request):
        try:
            body = await request.json()
            attempt_id = UUID(body['attempt_id'])
            outcome = body['outcome']
        except (KeyError, ValueError, TypeError, AttributeError):
            raise HTTPException(400) from None
        if outcome not in ('SENT', 'FAILED', 'UNKNOWN'):
            raise HTTPException(400)
        return await run_in_threadpool(record_report, request.path_params['delivery_id'], attempt_id, outcome)

    def record_report(delivery_id, attempt_id, outcome):
        with service.transaction() as conn:
            row = conn.execute("""
                SELECT attempt_id, status FROM callops.notification_deliveries WHERE id=%s FOR UPDATE
                """, (delivery_id,)).fetchone()
            if row is None or row['attempt_id'] != attempt_id or row['status'] not in ('CLAIMED', outcome):
                raise HTTPException(409)
            if row['status'] == 'CLAIMED':
                sent = outcome == 'SENT'
                wait = timedelta(hours=24) if sent else timedelta(minutes=5)
                conn.execute("""
                    UPDATE callops.notification_deliveries
                    SET status=%s, retry_at=%s, sent_count=sent_count+%s WHERE id=%s
                    """, (outcome, service.clock() + wait, int(sent), delivery_id))
        return JSONResponse({'status': outcome})

    def review(request):
        with service.transaction() as conn:
            row = conn.execute("""
                SELECT r.id, r.classification_status, r.expires_at, r.deletion_state
                FROM callops.notification_deliveries d JOIN callops.recordings r ON r.id=d.recording_id
                WHERE d.id=%s
                """, (request.path_params['delivery_id'],)).fetchone()
        if row is None:
            raise HTTPException(404)
        if row['classification_status'] == 'PRIVATE_EXCLUDED':
            return PlainTextResponse('사적 통화로 분류되었습니다.')
        if (row['classification_status'] == 'EXPIRED' or row['deletion_state'] != 'NONE'
                or (row['classification_status'] != 'BUSINESS_APPROVED' and row['expires_at'] <= service.clock())):
            return PlainTextResponse('검토 기한이 만료되었거나 통화가 삭제되었습니다.')
        return RedirectResponse(f"/recordings/{row['id']}", status_code=303)

    return [
        Route('/notification-api/claim', claim, methods=['POST']),
        Route('/notification-api/{delivery_id:uuid}/result', report, methods=['POST']),
        Route('/notification-review/{delivery_id:uuid}', review, name='notification_review'),
    ]
