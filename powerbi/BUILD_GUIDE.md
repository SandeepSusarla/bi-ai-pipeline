# Build guide: the Power BI report

Click-by-click steps for Power BI Desktop on Windows. Measures and their DAX are in [docs/metrics.md](../docs/metrics.md),
the checks in [validation.sql](validation.sql), the reasons in [decision 0008](../docs/decisions/0008-power-bi.md).
Menu names can differ slightly between Desktop versions.

## Step 1: key and Snowflake user (once)
1. In a WSL terminal, create an encrypted key. Choose a passphrase and keep it in your password manager:
   ```bash
   mkdir -p ~/.snowflake && chmod 700 ~/.snowflake
   openssl genrsa 2048 | openssl pkcs8 -topk8 -v2 aes-256-cbc -out ~/.snowflake/powerbi_svc.p8
   openssl rsa -in ~/.snowflake/powerbi_svc.p8 -pubout -out ~/.snowflake/powerbi_svc.pub
   chmod 600 ~/.snowflake/powerbi_svc.p8
   ```
2. Copy the private key to your Windows profile, outside any repo or synced folder:
   ```bash
   mkdir -p /mnt/c/Users/<you>/.snowflake && cp ~/.snowflake/powerbi_svc.p8 /mnt/c/Users/<you>/.snowflake/
   ```
3. Print the public key as one line: `grep -v 'PUBLIC KEY' ~/.snowflake/powerbi_svc.pub | tr -d '\n'; echo`
4. In Snowsight, open a worksheet, paste [14_powerbi_user.sql](../infra/snowflake/14_powerbi_user.sql), replace
   `<PASTE_PUBLIC_KEY>` **there**, and run it. Compare each check with its comment.

## Step 2: Desktop settings (before connecting)
**File > Options and settings > Options**, then:
- **Current file > Data Load:** untick *Auto date/time*, *Autodetect new relationships after data is loaded* and
  *Import relationships from data sources on first load*. We have our own date table, and guessed relationships would be wrong here.
- **Preview features:** if you see *Power BI Project (.pbip) save option* or the *TMDL* / *PBIR* formats, tick them.
  If they aren't listed, your version probably has them built in.

Then **File > Save as**, type **Power BI project files (.pbip)**, to `C:\pbi\bi-ai-pipeline\olist_sales.pbip`.
Use exactly this folder and name: `make pbi-sync` looks there.

## Step 3: connect
1. **Home > Transform data** opens Power Query. **Manage parameters > New parameter:** name `SnowflakeServer`, type Text,
   current value `<orgname>-<accountname>.snowflakecomputing.com` (`SNOWFLAKE_ACCOUNT` in `.env`, plus the ending).
2. **New source > More > Snowflake.** Server: switch the box to *Parameter* and choose `SnowflakeServer`. Warehouse: `TRANSFORM_WH`.
3. **Advanced options:** Role name `REPORTER`, Database `ANALYTICS`, and turn off *Include relationship columns*.
4. If asked for Import or DirectQuery, choose **Import**.
5. At sign-in choose **Key Pair** on the left: user `POWERBI_SVC`, the file `powerbi_svc.p8`, and its passphrase.
   Power BI keeps these in Windows, not in the project files.
6. In the Navigator open `ANALYTICS > MARTS` and tick `DIM_CUSTOMERS`, `DIM_DATE`, `DIM_PRODUCTS`, `DIM_SELLERS`,
   `FCT_ORDERS` and `FCT_ORDER_ITEMS`. Also tick `TABLES` in `ANALYTICS > INFORMATION_SCHEMA`. Click OK.

Seeing only MARTS and INFORMATION_SCHEMA is right: REPORTER can't read anything else.

## Step 4: shape the queries
Rename each query to lowercase (`fct_orders`). Then **Home > Choose columns** and keep only these. Fewer columns make a
smaller, clearer model.

| Query | Keep |
|-------|------|
| `fct_orders` | ORDER_ID, CUSTOMER_UNIQUE_ID, CUSTOMER_SK, ORDER_STATUS, PURCHASE_DATE, DAYS_TO_DELIVER, IS_DELIVERED_LATE, REVIEW_SCORE |
| `fct_order_items` | ORDER_ID, PRODUCT_ID, SELLER_ID, CUSTOMER_UNIQUE_ID, CUSTOMER_SK, ORDER_STATUS, PURCHASE_DATE, PRICE_USD, IS_FX_RATE_CARRIED_FORWARD |
| `dim_customers` | CUSTOMER_SK, CUSTOMER_UNIQUE_ID, CUSTOMER_CITY, CUSTOMER_STATE, IS_CURRENT |
| `dim_products` | PRODUCT_ID, PRODUCT_CATEGORY |
| `dim_sellers` | SELLER_ID, SELLER_CITY, SELLER_STATE |
| `dim_date` | DATE_DAY, YEAR_NUMBER, QUARTER_NUMBER, MONTH_NUMBER, MONTH_NAME, MONTH_START_DATE, DAY_NAME, ISO_DAY_OF_WEEK, IS_WEEKEND |

- **`dim_customers`:** its VALID_TO is 9999-12-31, and the driver may overflow on dates after 2262. A strange date or an error
  in the preview before this step is harmless, because the refresh only reads the columns you keep.
- **`dim_customers_current`:** right-click `dim_customers` > **Reference**, rename it, filter IS_CURRENT to TRUE, then remove
  CUSTOMER_SK and IS_CURRENT. A reference is like a view on another query.
- **`refresh_info`:** rename the `TABLES` query to this. In **Advanced Editor**, keep the lines up to the one that opens
  `TABLES`, add a comma after it, and replace the rest with the lines below. If that line's name isn't `TABLES_View`, use
  its name in the first line.
  ```
      Marts = Table.SelectRows(TABLES_View, each [TABLE_SCHEMA] = "MARTS"),
      Result = #table(
          type table [REFRESHED_AT_UTC = datetime, MARTS_BUILT_AT_UTC = datetime],
          {{
              DateTimeZone.RemoveZone(DateTimeZone.UtcNow()),
              DateTimeZone.RemoveZone(DateTimeZone.ToUtc(DateTimeZone.From(List.Max(Marts[LAST_ALTERED]))))
          }}
      )
  in
      Result
  ```

Check the types: PURCHASE_DATE, DATE_DAY and MONTH_START_DATE are *Date*, PRICE_USD is *Fixed decimal number*, the IS_ columns
are *True/False*. Then **Close & Apply**.

## Step 5: the model
In **Model view**, delete any relationship Desktop made by itself. **Manage relationships > New**, eight times. All are
one-to-many, cross-filter direction **Single**, active:

| One side | Many side |
|----------|-----------|
| `dim_date[DATE_DAY]` | `fct_orders[PURCHASE_DATE]` |
| `dim_date[DATE_DAY]` | `fct_order_items[PURCHASE_DATE]` |
| `dim_customers[CUSTOMER_SK]` | `fct_orders[CUSTOMER_SK]` |
| `dim_customers[CUSTOMER_SK]` | `fct_order_items[CUSTOMER_SK]` |
| `dim_customers_current[CUSTOMER_UNIQUE_ID]` | `fct_orders[CUSTOMER_UNIQUE_ID]` |
| `dim_customers_current[CUSTOMER_UNIQUE_ID]` | `fct_order_items[CUSTOMER_UNIQUE_ID]` |
| `dim_products[PRODUCT_ID]` | `fct_order_items[PRODUCT_ID]` |
| `dim_sellers[SELLER_ID]` | `fct_order_items[SELLER_ID]` |

`refresh_info` has no relationships. If Desktop proposes many-to-many, stop: a key on the "one" side isn't unique.

**The two customer tables.** dbt already did the date-range join (`purchased_at >= valid_from AND < valid_to`) and stored its
result in CUSTOMER_SK, so a plain relationship gives the address **at order time**. `dim_customers_current` has one row per
person and gives the address **today**. Use the first for "where did we sell?" and the second for "where do our customers
live now?". Never relate `dim_customers` on CUSTOMER_UNIQUE_ID: a person who moved has two rows there.

Then:
1. Select `dim_date` > **Table tools > Mark as date table** > DATE_DAY.
2. Select MONTH_NAME > **Column tools > Sort by column** > MONTH_NUMBER. Do the same for DAY_NAME with ISO_DAY_OF_WEEK.
   Otherwise April comes first.
3. Format MONTH_START_DATE as `mmm yyyy`.
4. Set *Summarize by* to **None** for YEAR_NUMBER, QUARTER_NUMBER, MONTH_NUMBER and ISO_DAY_OF_WEEK.
5. Hide (eye icon): both fact tables completely, `refresh_info`, every `_ID`, `_SK` and IS_CURRENT column, MONTH_NUMBER and
   ISO_DAY_OF_WEEK. Leave SELLER_ID visible: Olist has no seller names, so the scorecard needs it.
6. Rename what readers see: `Customer state (at order)` in `dim_customers`, `Customer state (today)` in `dim_customers_current`,
   the same pattern for the cities, and `Product category`, `Seller`, `Seller state`, `Seller city`. In `dim_date`: `Date`, `Year`,
   `Quarter`, `Month` (MONTH_START_DATE), `Month name`, `Day name`, `Is weekend`. The keys keep their Snowflake names.
7. On `fct_orders`, add the calculated column `Delivery result` (see metrics.md).

## Step 6: measures
1. **Home > Enter data**, one empty column, table name `_Measures`, **Load**.
2. Select `_Measures`, then **New measure** for each entry in [docs/metrics.md](../docs/metrics.md), from top to bottom.
3. In Model view, select each measure. Under **Properties**, set its **Description** (the first sentence in metrics.md) and its
   **Display folder** (the `Folder:` heading).
4. Formats: rates as percentage with 1 decimal, USD with thousands separators and 0 decimals (order value 2), scores 2 decimals,
   days 1 decimal, dates `yyyy-mm-dd`, times `yyyy-mm-dd hh:nn`.
5. Hide the table's empty column. The table then moves to the top of the list with a measure icon.

## Step 7: check the numbers before drawing anything
On a blank page, add a card for each headline measure. Run [validation.sql](validation.sql) in Snowsight and compare V0 to V8.
They must match exactly, apart from rounding. A mismatch is a model error, and is much easier to find now than on a finished page.

## Step 8: the pages
All pages: 16:9, one accent color plus greys, the same title position, slicers in one row at the top, and a footer with
`Data through`, `Marts built (UTC)` and `Report refreshed (UTC)`. Give each slicer the visual filter *Orders is not blank*, or it
offers years up to 2020 that have no data. On the seller page, use *Seller orders is not blank*. Set alt text on every chart.
Set font sizes once in a theme (View > Themes), not on each visual. After typing a number in the format pane, press Enter.

### Executive overview: how is the business doing?
- **Slicers:** Year, Customer state (at order).
- **Cards:** Revenue (USD), Orders, Average order value (USD), On-time delivery rate, Average review score, Repeat-customer rate.
- **Large chart:** Revenue (USD) by Month as a line. Orders in a second small chart under it, not on a second axis.
- **Below:** Revenue by Product category (bars, top 10), and Revenue by Customer state (at order) (bars, top 10).
- **Small card:** Carried-forward FX share, labelled "Revenue using an earlier day's FX rate".
- **Keep out:** a product slicer. Orders and rates would not react to it (see the table at the end of metrics.md).

### Delivery performance: do we keep our promises, and where not?
- **Slicers:** Year, Customer state (at order).
- **Cards:** Delivered orders, On-time delivery rate, Average delivery days, Average review score.
- **Trend:** On-time delivery rate by Month (line). Its axis need not start at zero, so say so in the title or subtitle.
- **Where:** columns of On-time delivery rate by state, sorted worst first, with the visual filter *Delivered orders at least 30*.
- **Why it matters:** two columns, Average review score by `Delivery result`, filtered to *is not blank*.
- **Note on the page:** "Recent months look faster than they are: slow orders are still on their way."

### Seller scorecard: which sellers need a conversation?
- **Slicers:** Year, Seller state, Product category.
- **Cards:** Revenue (USD), Seller orders, Seller on-time rate, Seller review score.
- **Scatter:** Seller orders (x), Seller on-time rate (y), one dot per Seller, size Revenue (USD), filter *Seller orders at least 30*.
  Below that, one late order moves the rate too much.
- **Table:** Seller, Seller state, Revenue (USD), Seller orders, Seller on-time rate, Seller review score. Same filter, sorted by revenue, with
  red text for a rate under 85%.
- **Note on the page:** "Orders with several sellers count for each. A late delivery can be the carrier's fault."
- **Check:** compare the top 10 rows with V10, with every slicer cleared.

## Step 9: save and hand over
1. Clear all slicers, go to the first page, **Ctrl+S**.
2. **File > Save as** > `.pbix`, to `C:\pbi\olist_sales.pbix`. This copy contains the data and still opens after the trial ends.
   Then reopen the `.pbip`, or your next edits go into the `.pbix`.
3. In WSL: `make pbi-sync`, then `make test`. The sync copies the project into `powerbi/` without the data, and replaces the
   Snowflake account address with a placeholder.

## Opening the project from a clone
Open `powerbi/olist_sales.pbip`. Set the parameter `SnowflakeServer` to your account, sign in and refresh. Git holds the model
and pages but no data, so this needs a running Snowflake account with the marts built.
