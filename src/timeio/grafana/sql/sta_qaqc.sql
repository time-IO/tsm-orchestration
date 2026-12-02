-- QC flags of one STA datastream, same output and filter as qaqc.sql
WITH sel AS (
    SELECT sta_datastream_id AS id
    FROM sta_datastream_links
    -- NULLIF guards the empty-variable phantom panel (no datastreams) from erroring
    WHERE sta_datastream_id = NULLIF('${{sta_datastream:raw}}', '') :: int
    AND t_uuid :: text = '{uuid}'
)
SELECT
    o."PHENOMENON_TIME_START" AS "time",
    1 AS "quality_flag",
    jsonb_build_object(
        'annotation', CAST(r.q ->> 'annotation' AS DECIMAL),
        'measure', r.q -> 'properties' ->> 'measure',
        'user_label', r.q -> 'properties' ->> 'userLabel'
    ) AS "qaqc_result"
FROM "OBSERVATIONS" o
-- result_quality is either an array of quality objects (use the last) or one object
CROSS JOIN LATERAL (
    SELECT CASE
        WHEN jsonb_typeof(o."RESULT_QUALITY") = 'array'
        THEN o."RESULT_QUALITY" -> -1
        ELSE o."RESULT_QUALITY"
    END AS q
) r
WHERE ${{show_qaqc_flags}} = 'True'
AND $__timeFilter(o."PHENOMENON_TIME_START")
AND o."DATASTREAM_ID" = (SELECT id FROM sel)
AND r.q ->> 'annotation' IS NOT NULL
AND r.q ->> 'annotation' NOT IN ('0.0', '-inf')
ORDER BY o."PHENOMENON_TIME_START" ASC
