# Metrics

Every measure in the Power BI report: what it means, its DAX and its grain. The SQL that checks each one is in
[powerbi/validation.sql](../powerbi/validation.sql). How to build them: [BUILD_GUIDE](../powerbi/BUILD_GUIDE.md).

## Rules shared by all measures
- **Valid order:** any status except `canceled` and `unavailable`. Used for revenue, orders and customers.
- **Delivered order:** status `delivered` **and** a delivery date. Used for everything about delivery. It is the same
  rule as the partner product.
- **Customer** = `customer_unique_id`, a person. Never `customer_id`: Olist issues a new one for every order.
- **Dates** are purchase dates. A delivery in February of a January order counts in January.
- **USD** uses the rate of the purchase day, or the last one before it on weekends and holidays.
- `KEEPFILTERS` adds our filter to what the reader selected. Without it, CALCULATE would replace a selection on that column.

## Measures

### Folder: Sales

#### Revenue (USD)
Item prices of valid orders in US dollars, without freight. **Grain:** order item. **Checked by:** V1.
```dax
Revenue (USD) =
CALCULATE (
    SUM ( fct_order_items[PRICE_USD] ),
    KEEPFILTERS ( NOT fct_order_items[ORDER_STATUS] IN { "canceled", "unavailable" } )
)
```

#### Orders
Number of valid orders. **Grain:** order. **Checked by:** V2.
```dax
Orders =
CALCULATE (
    COUNTROWS ( fct_orders ),
    KEEPFILTERS ( NOT fct_orders[ORDER_STATUS] IN { "canceled", "unavailable" } )
)
```

#### Average order value (USD)
Revenue divided by orders. **Grain:** order. **Checked by:** V3.
```dax
Average order value (USD) = DIVIDE ( [Revenue (USD)], [Orders] )
```

### Folder: Customers

#### Customers
Different people with a valid order. **Grain:** person. **Checked by:** V6.
```dax
Customers =
CALCULATE (
    DISTINCTCOUNT ( fct_orders[CUSTOMER_UNIQUE_ID] ),
    KEEPFILTERS ( NOT fct_orders[ORDER_STATUS] IN { "canceled", "unavailable" } )
)
```

#### Repeat-customer rate
Share of customers with two or more valid orders in the selected period. **Grain:** person. **Checked by:** V6.
```dax
Repeat-customer rate =
VAR RepeatCustomers =
    COUNTROWS ( FILTER ( VALUES ( fct_orders[CUSTOMER_UNIQUE_ID] ), [Orders] >= 2 ) )
RETURN
    DIVIDE ( RepeatCustomers, [Customers] )
```
The period matters: someone who bought in March and in May is not a repeat customer of March. So show it for a long
period, never per month.

### Folder: Delivery

#### Delivered orders
Orders with status delivered and a delivery date. **Grain:** order. **Checked by:** V4.
```dax
Delivered orders =
CALCULATE (
    COUNTROWS ( fct_orders ),
    KEEPFILTERS ( fct_orders[ORDER_STATUS] = "delivered" ),
    KEEPFILTERS ( NOT ISBLANK ( fct_orders[DAYS_TO_DELIVER] ) )
)
```

#### On-time delivery rate
Share of delivered orders that arrived on or before the promised date. **Grain:** order. **Checked by:** V4.
```dax
On-time delivery rate =
DIVIDE (
    CALCULATE ( [Delivered orders], KEEPFILTERS ( fct_orders[IS_DELIVERED_LATE] = FALSE () ) ),
    [Delivered orders]
)
```
In DAX, `BLANK () = FALSE ()` is true, so an undelivered order would count as on time. `[Delivered orders]` removes those
rows first.

#### Average delivery days
Average calendar days from purchase to delivery, for delivered orders. **Grain:** order. **Checked by:** V4.
```dax
Average delivery days =
CALCULATE (
    AVERAGE ( fct_orders[DAYS_TO_DELIVER] ),
    KEEPFILTERS ( fct_orders[ORDER_STATUS] = "delivered" )
)
```
The newest months look faster than they are: their slow orders have not arrived yet.

### Folder: Reviews

#### Average review score
Average score (1 to 5) of the latest review per order, any status. **Grain:** order with a review. **Checked by:** V5.
```dax
Average review score = AVERAGE ( fct_orders[REVIEW_SCORE] )
```

### Folder: Sellers

`dim_sellers` filters `fct_order_items` but not `fct_orders`, because an order can have several sellers. These measures
carry the selected sellers' order IDs over to `fct_orders` with
[TREATAS](https://learn.microsoft.com/en-us/dax/treatas-function), which works like `WHERE order_id IN (SELECT ...)`. An
order with two sellers counts for both, so sellers don't add up to the total.

#### Seller orders
Valid orders with at least one item from the selected sellers. **Grain:** order. **Checked by:** V10.
```dax
Seller orders =
CALCULATE (
    DISTINCTCOUNT ( fct_order_items[ORDER_ID] ),
    KEEPFILTERS ( NOT fct_order_items[ORDER_STATUS] IN { "canceled", "unavailable" } )
)
```

#### Seller on-time rate
On-time delivery rate of the orders containing the selected sellers' items. **Grain:** order. **Checked by:** V10.
```dax
Seller on-time rate =
CALCULATE (
    [On-time delivery rate],
    TREATAS ( VALUES ( fct_order_items[ORDER_ID] ), fct_orders[ORDER_ID] )
)
```

#### Seller review score
Average review score of the orders containing the selected sellers' items. **Grain:** order with a review. **Checked by:** V10.
```dax
Seller review score =
CALCULATE (
    [Average review score],
    TREATAS ( VALUES ( fct_order_items[ORDER_ID] ), fct_orders[ORDER_ID] )
)
```

### Folder: Data quality

#### Carried-forward FX share
Share of revenue converted with an earlier day's rate, because none was published on the purchase day. **Grain:** order item. **Checked by:** V7.
```dax
Carried-forward FX share =
DIVIDE (
    CALCULATE ( [Revenue (USD)], KEEPFILTERS ( fct_order_items[IS_FX_RATE_CARRIED_FORWARD] = TRUE () ) ),
    [Revenue (USD)]
)
```

#### Data through
Latest purchase date in the data, whatever is selected. **Grain:** whole model. **Checked by:** V8.
```dax
Data through = CALCULATE ( MAX ( fct_orders[PURCHASE_DATE] ), REMOVEFILTERS () )
```

#### Marts built (UTC)
When dbt last built the marts in Snowflake. **Grain:** whole model. **Checked by:** V8.
```dax
Marts built (UTC) = MAX ( refresh_info[MARTS_BUILT_AT_UTC] )
```

#### Report refreshed (UTC)
When Power BI last imported the data. **Grain:** whole model. **Checked by:** the time you clicked Refresh.
```dax
Report refreshed (UTC) = MAX ( refresh_info[REFRESHED_AT_UTC] )
```

## Calculated column: Delivery result
`fct_orders[Delivery result]` is `On time` or `Late` for delivered orders and blank for the rest. It exists only to group a chart;
a measure can't be an axis. It checks for a delivery date first, for the same reason as the on-time rate.

## Which filters work with which measures
| Measures | Date, customer | Product, seller |
|----------|----------------|-----------------|
| Revenue (USD), Seller orders, Carried-forward FX share | yes | yes |
| Seller on-time rate, Seller review score | yes | yes, through TREATAS |
| Orders, Average order value (USD), Customers, Repeat-customer rate, Delivery, Average review score | yes | **no**: the number stays the same |

So a product or seller slicer belongs only on a page whose visuals all use the first two rows.
