{#- Saturday and Sunday (ISO day of week 6 and 7). -#}
{% macro is_weekend(ts) -%}
(isodow({{ ts }}) in (6, 7))
{%- endmacro %}


{% macro day_type(ts) -%}
case when {{ is_weekend(ts) }} then 'Weekend' else 'Weekday' end
{%- endmacro %}
