-- Bronze: zone lookup as landed, all columns VARCHAR; typed in silver.
select
    * exclude (filename),
    filename          as _source_file,
    current_timestamp as _loaded_at
from {{ source('landing', 'taxi_zones') }}
