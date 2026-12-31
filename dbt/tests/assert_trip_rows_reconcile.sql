-- Bronze rows = clean rows + rejected rows: catches lost or duplicated rows in silver.
select
    b.n as bronze_rows,
    s.n as silver_rows,
    r.n as rejected_rows
from (select count(*) as n from {{ ref('bronze_yellow_trips') }}) as b
cross join (select count(*) as n from {{ ref('silver_yellow_trips') }}) as s
cross join (select count(*) as n from {{ ref('silver_yellow_trip_rejects') }}) as r
where b.n <> s.n + r.n
