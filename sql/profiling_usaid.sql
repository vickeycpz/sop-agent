-- Profiling queries for the USAID Supply Chain Shipment Pricing (SCMS) data.
-- Column names are the source names in snake_case ("Scheduled Delivery Date" -> scheduled_delivery_date).
-- "-- requires:" lists the columns a query needs; if your file names them differently,
-- the query is skipped and the report tells you which column is missing.
-- parse_d(text) is a macro created by profile_data.py: it turns the date text into a timestamp,
-- or NULL when the value is not a date (for example "Date Not Captured").

-- name: us_overview
-- title: Coverage
-- requires: vendor, country, product_group, scheduled_delivery_date
SELECT
    count(*)                                AS shipment_lines,
    count(DISTINCT vendor)                  AS vendors,
    count(DISTINCT country)                 AS countries,
    count(DISTINCT product_group)           AS product_groups,
    min(parse_d(scheduled_delivery_date))   AS first_scheduled_delivery,
    max(parse_d(scheduled_delivery_date))   AS last_scheduled_delivery
FROM raw.usaid_scms_shipments;

-- name: us_delivery_by_mode
-- title: On-time delivery by shipment mode
-- note: days_late = delivered to client date - scheduled delivery date. On time = 0 or fewer days late.
-- requires: shipment_mode, scheduled_delivery_date, delivered_to_client_date
WITH d AS (
    SELECT
        coalesce(nullif(trim(shipment_mode), ''), '(blank)') AS shipment_mode,
        date_diff('day', parse_d(scheduled_delivery_date), parse_d(delivered_to_client_date)) AS days_late
    FROM raw.usaid_scms_shipments
)
SELECT
    shipment_mode,
    count(*)                                                                    AS lines,
    count(days_late)                                                            AS lines_with_both_dates,
    round(100.0 * avg(CASE WHEN days_late <= 0 THEN 1 ELSE 0 END) FILTER (WHERE days_late IS NOT NULL), 1) AS on_time_pct,
    round(avg(days_late) FILTER (WHERE days_late > 0), 1)                       AS avg_days_late_when_late,
    quantile_cont(days_late, 0.9)                                               AS p90_days_late
FROM d
GROUP BY shipment_mode
ORDER BY lines DESC;

-- name: us_delivery_by_vendor
-- title: On-time delivery by vendor (15 vendors with the most lines)
-- requires: vendor, scheduled_delivery_date, delivered_to_client_date
WITH d AS (
    SELECT
        vendor,
        date_diff('day', parse_d(scheduled_delivery_date), parse_d(delivered_to_client_date)) AS days_late
    FROM raw.usaid_scms_shipments
)
SELECT
    vendor,
    count(*)                                                                    AS lines,
    round(100.0 * avg(CASE WHEN days_late <= 0 THEN 1 ELSE 0 END) FILTER (WHERE days_late IS NOT NULL), 1) AS on_time_pct,
    round(avg(days_late) FILTER (WHERE days_late > 0), 1)                       AS avg_days_late_when_late
FROM d
GROUP BY vendor
ORDER BY lines DESC
LIMIT 15;

-- name: us_lead_time
-- title: Lead time from PO sent to vendor until delivery to client, by product group (days)
-- note: Many lines have no PO date (text such as "N/A - From RDC": shipped from a regional distribution centre, not ordered from a vendor), so check lines_with_dates before trusting a number.
-- requires: product_group, po_sent_to_vendor_date, delivered_to_client_date
WITH d AS (
    SELECT
        product_group,
        date_diff('day', parse_d(po_sent_to_vendor_date), parse_d(delivered_to_client_date)) AS lead_days
    FROM raw.usaid_scms_shipments
)
SELECT
    product_group,
    count(*)                            AS lines,
    count(lead_days)                    AS lines_with_dates,
    quantile_cont(lead_days, 0.5)       AS p50_lead_days,
    quantile_cont(lead_days, 0.9)       AS p90_lead_days,
    round(avg(lead_days), 1)            AS avg_lead_days
FROM d
GROUP BY product_group
ORDER BY lines DESC;

-- name: us_price_spread
-- title: Unit price spread across vendors for the same product (15 products with the most lines)
-- note: A high max/min ratio is a negotiation signal, but check pack size, timing and country before concluding.
-- requires: molecule_test_type, dosage, dosage_form, vendor, unit_price
WITH p AS (
    SELECT
        molecule_test_type,
        dosage,
        dosage_form,
        vendor,
        try_cast(unit_price AS DOUBLE) AS unit_price
    FROM raw.usaid_scms_shipments
)
SELECT
    molecule_test_type,
    dosage,
    dosage_form,
    count(DISTINCT vendor)                       AS vendors,
    count(*)                                     AS lines,
    round(min(unit_price), 4)                    AS min_unit_price,
    round(median(unit_price), 4)                 AS median_unit_price,
    round(max(unit_price), 4)                    AS max_unit_price,
    round(max(unit_price) / nullif(min(unit_price), 0), 1) AS max_min_ratio
FROM p
WHERE unit_price > 0
GROUP BY 1, 2, 3
HAVING count(DISTINCT vendor) >= 2
ORDER BY lines DESC
LIMIT 15;

-- name: us_vendor_concentration
-- title: Spend by vendor (top 10)
-- requires: vendor, line_item_value
SELECT
    vendor,
    count(*)                                                    AS lines,
    round(sum(try_cast(line_item_value AS DOUBLE)))             AS value_usd,
    round(100.0 * sum(try_cast(line_item_value AS DOUBLE))
          / sum(sum(try_cast(line_item_value AS DOUBLE))) OVER (), 1) AS pct_of_total_value
FROM raw.usaid_scms_shipments
GROUP BY vendor
ORDER BY value_usd DESC NULLS LAST
LIMIT 10;
