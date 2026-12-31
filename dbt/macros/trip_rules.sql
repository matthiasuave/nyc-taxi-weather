{#- Trip business rules. Each returns a SQL expression over the columns listed
    under "Needs". Thresholds are vars in dbt_project.yml. -#}


{#- Why a trip is rejected (null = clean). The first matching rule wins.
    Needs: pickup_at, dropoff_at, duplicate_rank, total_amount, fare_amount,
    trip_distance_miles, _source_period, has_known_pickup_zone, has_known_dropoff_zone. -#}
{% macro trip_reject_reason() -%}
case
    when pickup_at is null or dropoff_at is null                       then 'missing_timestamp'
    when duplicate_rank > 1                                             then 'duplicate'
    when total_amount < 0 or fare_amount < 0                            then 'negative_amount'
    when date_trunc('month', pickup_at) <> _source_period               then 'pickup_outside_file_period'
    when dropoff_at < pickup_at                                         then 'dropoff_before_pickup'
    when dropoff_at = pickup_at                                         then 'zero_duration'
    when dropoff_at - pickup_at > interval ({{ var('max_trip_duration_hours') }}) hour
                                                                        then 'duration_too_long'
    when not (has_known_pickup_zone and has_known_dropoff_zone)         then 'unknown_location_id'
    when fare_amount = 0                                                then 'zero_fare'
    when fare_amount > {{ var('max_fare_amount') }}                     then 'implausible_fare'
    when trip_distance_miles > {{ var('max_trip_distance_miles') }}     then 'implausible_distance'
end
{%- endmacro %}


{#- A "tip" above the fare and above a floor (e.g. $453 on a $3 fare) is not a gratuity.
    Needs: tip_amount, fare_amount. -#}
{% macro is_tip_outlier() -%}
(tip_amount > fare_amount and tip_amount > {{ var('tip_outlier_floor') }})
{%- endmacro %}


{#- Trips that count towards tip %: the meter must record the tip.
      * card only (payment type 1): cash tips are not recorded;
      * not rate code 99 or unknown: ~350k such card trips, 2 with a tip;
      * not reversed, not a tip outlier.
    Needs: payment_type_id, rate_code_id, is_reversed, tip_amount, fare_amount. -#}
{% macro is_tip_eligible() -%}
(
    payment_type_id = 1
    and coalesce(rate_code_id, 99) <> 99
    and not is_reversed
    and not {{ is_tip_outlier() }}
)
{%- endmacro %}
