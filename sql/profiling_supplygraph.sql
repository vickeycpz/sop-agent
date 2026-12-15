-- Profiling queries for SupplyGraph (FMCG manufacturer, daily data, 2023-01-01 to 2023-08-09).
-- Each query starts with "-- name:". profile_data.py runs them all and writes the results
-- to reports/data_profile_auto.md. You can also copy any query into DuckDB and explore.

-- name: sg_overview
-- title: Coverage
SELECT
    count(DISTINCT product_key) AS product_columns,
    count(DISTINCT product)     AS unique_product_codes,
    count(DISTINCT date)        AS days,
    min(date)               AS first_date,
    max(date)               AS last_date
FROM raw.supplygraph_daily;

-- name: sg_data_quality
-- title: Data quality checks
-- note: Each failing check becomes a cleaning rule in dbt staging and a dbt test. Known case: the daily files have a column POP001L12P.1 (different numbers from POP001L12P) that is not in the product master, which lists POP001L12P twice.
SELECT 'column names repeated exactly within a daily file' AS check_name,
       count(*) AS issues
FROM (SELECT product FROM raw.supplygraph_daily
      GROUP BY product HAVING count(DISTINCT product_key) > 1)
UNION ALL
SELECT 'products listed more than once in the product master', count(*)
FROM (SELECT product FROM raw.supplygraph_products GROUP BY product HAVING count(*) > 1)
UNION ALL
SELECT 'duplicate rows in the product-plant-storage mapping', count(*) - count(DISTINCT (product, plant, storage_location))
FROM raw.supplygraph_product_plant_storage
UNION ALL
SELECT 'products in the daily data but not in the product master', count(DISTINCT product)
FROM raw.supplygraph_daily AS d
WHERE NOT EXISTS (SELECT 1 FROM raw.supplygraph_products AS m WHERE m.product = d.product)
UNION ALL
SELECT 'negative values', count(*) FROM raw.supplygraph_daily WHERE units < 0 OR tons < 0
UNION ALL
SELECT 'missing values (units or tons)', count(*) FROM raw.supplygraph_daily WHERE units IS NULL OR tons IS NULL
UNION ALL
SELECT 'non-whole unit values (fractions of a unit)', count(*) FROM raw.supplygraph_daily WHERE units <> round(units);

-- name: sg_cascade_totals
-- title: The volume cascade: totals per stage over the whole period
-- note: Sales order = demand, production = supply made, factory issue = shipped out of the factory, delivery = delivered to distributors (sales). pct_zero_days shows how sparse the daily data is.
SELECT
    metric,
    round(sum(units))                                        AS units,
    round(sum(tons), 1)                                      AS tons,
    round(100.0 * avg(CASE WHEN units = 0 THEN 1 ELSE 0 END), 1) AS pct_zero_days
FROM raw.supplygraph_daily
GROUP BY metric
ORDER BY CASE metric
    WHEN 'sales_order' THEN 1 WHEN 'production' THEN 2
    WHEN 'factory_issue' THEN 3 ELSE 4 END;

-- name: sg_monthly
-- title: Monthly cascade and delivery vs. order
-- note: August only has 9 days of data.
SELECT
    strftime(date_trunc('month', date), '%Y-%m')                     AS month,
    round(sum(units) FILTER (WHERE metric = 'sales_order'))          AS sales_order,
    round(sum(units) FILTER (WHERE metric = 'production'))           AS production,
    round(sum(units) FILTER (WHERE metric = 'factory_issue'))        AS factory_issue,
    round(sum(units) FILTER (WHERE metric = 'delivery'))             AS delivery,
    round(100.0 * sum(units) FILTER (WHERE metric = 'delivery')
          / nullif(sum(units) FILTER (WHERE metric = 'sales_order'), 0), 1) AS delivery_vs_order_pct
FROM raw.supplygraph_daily
GROUP BY 1
ORDER BY 1;

-- name: sg_product_gap
-- title: Products with the largest gap between sales orders and deliveries (top 15)
-- note: A positive gap means demand that was not delivered in the period (backlog or lost sales).
WITH p AS (
    SELECT
        product_key,
        any_value(product)                               AS product,
        sum(units) FILTER (WHERE metric = 'sales_order') AS so,
        sum(units) FILTER (WHERE metric = 'production')  AS prod,
        sum(units) FILTER (WHERE metric = 'delivery')    AS dlv
    FROM raw.supplygraph_daily
    GROUP BY product_key
)
SELECT
    p.product_key,
    m.product_group,
    m.product_subgroup,
    round(so)                          AS sales_order,
    round(prod)                        AS production,
    round(dlv)                         AS delivery,
    round(so - dlv)                    AS order_minus_delivery,
    round(100.0 * dlv / nullif(so, 0), 1) AS delivery_vs_order_pct
FROM p
LEFT JOIN (SELECT DISTINCT product, product_group, product_subgroup
           FROM raw.supplygraph_products) AS m USING (product)
ORDER BY order_minus_delivery DESC
LIMIT 15;

-- name: sg_weekly_shortfalls
-- title: Weeks where a product delivered less than 80% of what was ordered (top 15 products)
-- note: Weekly buckets can split an order and its delivery across two weeks, so treat single weeks with care; repeated weeks point to a real supply problem.
WITH w AS (
    SELECT
        product_key,
        date_trunc('week', date)                          AS week,
        sum(units) FILTER (WHERE metric = 'sales_order')  AS so,
        sum(units) FILTER (WHERE metric = 'delivery')     AS dlv
    FROM raw.supplygraph_daily
    GROUP BY 1, 2
)
SELECT
    product_key,
    count(*) FILTER (WHERE so > 0)                       AS weeks_with_orders,
    count(*) FILTER (WHERE so > 0 AND dlv < 0.8 * so)    AS weeks_below_80pct,
    round(sum(so - dlv) FILTER (WHERE so > 0 AND dlv < 0.8 * so)) AS units_short_in_those_weeks
FROM w
GROUP BY product_key
HAVING count(*) FILTER (WHERE so > 0 AND dlv < 0.8 * so) > 0
ORDER BY units_short_in_those_weeks DESC
LIMIT 15;

-- name: sg_group_summary
-- title: Cascade by product group
-- note: A blank group = a product column missing from the product master (see data quality checks).
SELECT
    m.product_group,
    count(DISTINCT d.product_key)                                     AS products,
    round(sum(d.units) FILTER (WHERE d.metric = 'sales_order'))       AS sales_order,
    round(sum(d.units) FILTER (WHERE d.metric = 'production'))        AS production,
    round(sum(d.units) FILTER (WHERE d.metric = 'delivery'))          AS delivery,
    round(100.0 * sum(d.units) FILTER (WHERE d.metric = 'delivery')
          / nullif(sum(d.units) FILTER (WHERE d.metric = 'sales_order'), 0), 1) AS delivery_vs_order_pct
FROM raw.supplygraph_daily AS d
LEFT JOIN (SELECT DISTINCT product, product_group, product_subgroup
           FROM raw.supplygraph_products) AS m USING (product)
GROUP BY 1
ORDER BY sales_order DESC;

-- name: sg_plant_sharing
-- title: Plants shared by the most products (top 10)
-- note: Products that share a plant share capacity: one plant problem can hit all of them at once, like a shared bulk at a CMO.
SELECT
    plant,
    count(DISTINCT product)          AS products,
    count(DISTINCT storage_location) AS storage_locations
FROM raw.supplygraph_product_plant_storage
GROUP BY plant
ORDER BY products DESC
LIMIT 10;

-- name: sg_plants_per_product
-- title: How many plants each product is linked to (top 10)
SELECT
    product,
    count(DISTINCT plant)            AS plants,
    count(DISTINCT storage_location) AS storage_locations
FROM raw.supplygraph_product_plant_storage
GROUP BY product
ORDER BY plants DESC, product
LIMIT 10;
