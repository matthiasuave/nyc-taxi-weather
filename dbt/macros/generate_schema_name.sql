{#- Schemas are named bronze / silver / gold / reference, not dbt's default
    "<target>_<custom>". A dev/CI prefix would go here. -#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}{{ target.schema }}{%- else -%}{{ custom_schema_name | trim }}{%- endif -%}
{%- endmacro %}
