-- Silver: every bronze trip row, typed, with a reject_reason (null = clean).
-- Split into silver_yellow_trips (clean) and silver_yellow_trip_rejects, so no
-- row is silently dropped (tests/assert_trip_rows_reconcile.sql).

with renamed as (
    select
        cast("VendorID" as integer)              as vendor_id,
        cast(tpep_pickup_datetime as timestamp)  as pickup_at,
        cast(tpep_dropoff_datetime as timestamp) as dropoff_at,
        cast(passenger_count as integer)         as passenger_count,
        -- decimal, not double: exact sums, so every build gives identical results
        cast(trip_distance as decimal(10, 2))    as trip_distance_miles,
        cast("RatecodeID" as integer)            as rate_code_id,
        store_and_fwd_flag = 'Y'                 as is_store_and_forward,
        cast("PULocationID" as integer)          as pickup_location_id,
        cast("DOLocationID" as integer)          as dropoff_location_id,
        cast(payment_type as integer)            as payment_type_id,
        cast(fare_amount as decimal(10, 2))           as fare_amount,
        cast(extra as decimal(10, 2))                 as extra_amount,
        cast(mta_tax as decimal(10, 2))               as mta_tax_amount,
        cast(tip_amount as decimal(10, 2))            as tip_amount,
        cast(tolls_amount as decimal(10, 2))          as tolls_amount,
        cast(improvement_surcharge as decimal(10, 2)) as improvement_surcharge_amount,
        cast(congestion_surcharge as decimal(10, 2))  as congestion_surcharge_amount,
        cast("Airport_fee" as decimal(10, 2))         as airport_fee_amount,
        cast(cbd_congestion_fee as decimal(10, 2))    as cbd_congestion_fee_amount,
        cast(total_amount as decimal(10, 2))          as total_amount,
        _source_file,
        _source_period,
        _loaded_at
    from {{ ref('bronze_yellow_trips') }}
),

-- The feed has no trip ID: hash every column, so only exact duplicates share one.
keyed as (
    select
        {{ dbt_utils.generate_surrogate_key([
            'vendor_id', 'pickup_at', 'dropoff_at', 'passenger_count', 'trip_distance_miles',
            'rate_code_id', 'is_store_and_forward', 'pickup_location_id', 'dropoff_location_id',
            'payment_type_id', 'fare_amount', 'extra_amount', 'mta_tax_amount', 'tip_amount',
            'tolls_amount', 'improvement_surcharge_amount', 'congestion_surcharge_amount',
            'airport_fee_amount', 'cbd_congestion_fee_amount', 'total_amount',
        ]) }} as trip_id,
        *
    from renamed
),

ranked as (
    select
        *,
        row_number() over (partition by trip_id order by _source_file) as duplicate_rank
    from keyed
),

-- A refund is a second row with negated amounts mirroring the original trip
-- (~90% of negative rows match one). The negative row is rejected; the original
-- still counts as demand but is flagged is_reversed and left out of fares and tips.
reversals as (
    select distinct
        vendor_id, pickup_at, dropoff_at, pickup_location_id, dropoff_location_id,
        -total_amount as original_total_amount
    from keyed
    where total_amount < 0
),

zones as (
    select location_id from {{ ref('silver_taxi_zones') }}
),

with_context as (
    select
        r.*,
        rv.vendor_id is not null      as is_reversed,
        pz.location_id is not null    as has_known_pickup_zone,
        dz.location_id is not null    as has_known_dropoff_zone
    from ranked as r
    left join reversals as rv
        on  rv.vendor_id = r.vendor_id
        and rv.pickup_at = r.pickup_at
        and rv.dropoff_at = r.dropoff_at
        and rv.pickup_location_id = r.pickup_location_id
        and rv.dropoff_location_id = r.dropoff_location_id
        and rv.original_total_amount = r.total_amount
    left join zones as pz on pz.location_id = r.pickup_location_id
    left join zones as dz on dz.location_id = r.dropoff_location_id
)

-- Rules: macros/trip_rules.sql
select
    * exclude (has_known_pickup_zone, has_known_dropoff_zone),
    {{ trip_reject_reason() }} as reject_reason
from with_context
