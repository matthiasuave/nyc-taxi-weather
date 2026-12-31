-- Bronze: trips exactly as published (original names and types) plus lineage columns.
select
    *  exclude (filename),
    filename                                                        as _source_file,
    cast(regexp_extract(filename, '(\d{4}-\d{2})\.parquet$', 1) || '-01' as date)
                                                                    as _source_period,
    current_timestamp                                               as _loaded_at
from {{ source('landing', 'yellow_trips') }}
