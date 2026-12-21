{# Shared column descriptions, used with {{ doc('name') }} in the YAML files. #}

{% docs order_id %}Olist order identifier (32-character hex).{% enddocs %}
{% docs order_item_id %}Position of the item within its order, starting at 1. Unique only together with order_id.{% enddocs %}
{% docs payment_sequential %}Number of the payment within its order, starting at 1. An order paid with a voucher and a card has two. Unique only together with order_id.{% enddocs %}
{% docs customer_id %}Olist customer identifier. Olist issues a new one for every order, so it is not a person; see customer_unique_id.{% enddocs %}
{% docs customer_unique_id %}Identifies a person across their orders. The durable key of dim_customers.{% enddocs %}
{% docs customer_sk %}Surrogate key of the dim_customers version (address) that was current when the order was placed.{% enddocs %}
{% docs product_id %}Olist product identifier.{% enddocs %}
{% docs seller_id %}Olist seller identifier.{% enddocs %}
{% docs zip_code_prefix %}First five digits of a Brazilian postal code, as text so leading zeros are kept.{% enddocs %}
{% docs city %}City name in lowercase Portuguese, as Olist records it.{% enddocs %}
{% docs state %}Two-letter Brazilian state code, for example SP.{% enddocs %}
{% docs latitude %}Average latitude of the zip code prefix, from the points inside Brazil. Null if it has none.{% enddocs %}
{% docs longitude %}Average longitude of the zip code prefix, from the points inside Brazil. Null if it has none.{% enddocs %}
{% docs order_status %}Order status: created, approved, invoiced, processing, shipped, delivered, canceled or unavailable. Changes after the purchase.{% enddocs %}
{% docs purchased_at %}When the customer placed the order (Brazil local time, no time zone).{% enddocs %}
{% docs purchase_date %}Date of purchased_at. Joins to dim_date.date_day.{% enddocs %}
{% docs created_at %}When the row was created in the shop database (simulated business time).{% enddocs %}
{% docs updated_at %}When the row last changed in the shop database (simulated business time). Incremental models use it as their watermark.{% enddocs %}
{% docs loaded_at %}When the row was loaded into RAW (real time): dlt's load start, or the COPY scan time for files. Used for freshness.{% enddocs %}
{% docs brl_to_usd_rate %}US dollars per Brazilian real on the purchase date: the latest ECB rate on or before that date.{% enddocs %}
{% docs price_brl %}Item price in Brazilian reais, excluding freight.{% enddocs %}
{% docs freight_value_brl %}Freight charged for the item in Brazilian reais. An order's freight is split across its items.{% enddocs %}
