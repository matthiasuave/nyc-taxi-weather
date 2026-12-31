-- Silver: quarantined trip rows and why. Kept, not deleted, for audit and replay.
select
    reject_reason,
    * exclude (reject_reason, duplicate_rank)
from {{ ref('silver_trips_validated') }}
where reject_reason is not null
