-- Warn when a month's reject rate exceeds var('max_reject_rate'). A jump
-- usually means the source changed, not that trips got worse.
{{ config(severity = 'warn') }}

select
    _source_period,
    count(*) filter (where reject_reason is not null) * 1.0 / count(*) as reject_rate
from {{ ref('silver_trips_validated') }}
group by _source_period
having reject_rate > {{ var('max_reject_rate') }}
