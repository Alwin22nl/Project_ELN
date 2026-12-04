BEGIN;

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_limit_batch_notification
ON notifications (
    user_id,
    notification_type,
    reference_type,
    reference_id
)
WHERE is_active = TRUE
    AND reference_type = 'limit_batch';

INSERT INTO notifications (
    user_id,
    notification_type,
    title,
    message,
    reference_type,
    reference_id,
    link,
    is_read,
    read_at,
    is_active,
    created_at
)
SELECT DISTINCT ON (n.user_id, lf.sample_id)
    n.user_id,
    'limit_exceeded',
    'Limietoverschrijding — ' || s.batch_nr,
    'Deze batch bevat meetresultaten buiten de ingestelde productlimieten. '
        || 'Bekijk de geregistreerde overschrijdingen.',
    'limit_batch',
    lf.sample_id,
    '/limits/exceedances',
    BOOL_AND(n.is_read) OVER (
        PARTITION BY n.user_id, lf.sample_id
    ),
    CASE
        WHEN BOOL_AND(n.is_read) OVER (
            PARTITION BY n.user_id, lf.sample_id
        )
        THEN MAX(n.created_at) OVER (
            PARTITION BY n.user_id, lf.sample_id
        )
        ELSE NULL
    END,
    TRUE,
    MAX(n.created_at) OVER (
        PARTITION BY n.user_id, lf.sample_id
    )
FROM notifications AS n
JOIN limit_flags AS lf
    ON n.reference_type = 'limit_flag'
    AND n.reference_id = lf.limit_flag_id
JOIN samples AS s
    ON s.sample_id = lf.sample_id
WHERE n.notification_type = 'limit_exceeded'
    AND n.is_active = TRUE
ORDER BY n.user_id, lf.sample_id, n.created_at DESC
ON CONFLICT (
    user_id,
    notification_type,
    reference_type,
    reference_id
)
WHERE is_active = TRUE
    AND reference_type = 'limit_batch'
DO UPDATE SET
    title = EXCLUDED.title,
    message = EXCLUDED.message,
    link = EXCLUDED.link,
    is_read = EXCLUDED.is_read,
    read_at = CASE
        WHEN EXCLUDED.is_read THEN COALESCE(
            notifications.read_at,
            EXCLUDED.read_at
        )
        ELSE NULL
    END,
    created_at = EXCLUDED.created_at;

UPDATE notifications
SET is_active = FALSE
WHERE notification_type = 'limit_exceeded'
    AND reference_type = 'limit_flag'
    AND is_active = TRUE;

COMMIT;
