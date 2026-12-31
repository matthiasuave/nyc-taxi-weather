-- One row per hour, required by MetricFlow. Wide range so new months always fit.
select cast(h as timestamp) as date_hour
from generate_series(timestamp '2020-01-01', timestamp '2031-01-01', interval 1 hour) as t(h)
