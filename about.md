#### What it is

The Retail Insights Assistant is a web app that answers sales questions asked in plain English. A user types a question such as "Which stores had the biggest drop in sales month over month?" and gets back a one- or two-sentence answer, a chart and a table within seconds.

It is built for store managers and merchandisers who make daily calls on stock, markdowns and staffing. Today those questions often wait for an analyst or a scheduled report; the app lets people ask directly, without writing queries and without any ability to change data.

#### The business setting

The app is set up for Verdi Home and Style, a fictional off-price apparel and home retailer with 10 stores across five Florida regions. All of its data is synthetic, generated to look and behave like a real retailer's.

| Data | What it covers |
| --- | --- |
| Stores | 10 stores in Tampa Bay, Southwest, Central, Southeast and North Florida |
| Products | 300 products across Apparel (Women's, Men's, Kids, Shoes, Accessories) and Home (Bedding, Bath, Kitchen, Decor, Outdoor), with brand and pricing |
| Sales | About 486,000 daily records from 1 Dec 2025 to 30 Nov 2026: units, gross revenue, discounts, net revenue |

The sales history includes the patterns a buyer would expect: a holiday peak and Black Friday spike, a Florida winter-season lift, a summer dip, back-to-school demand for Kids and Shoes, and end-of-season clearance. A few store-level events are built in, such as a remodel dip in Fort Myers and a storm closure in Jacksonville.

#### What it does

Each answer comes in four parts:

- **A short written answer** in one or two sentences.
- **A chart chosen automatically**: a line chart for trends over time, a bar chart for rankings, or no chart when a table reads better.
- **The underlying table** of results.
- **The query behind the answer**, available to expand, so anyone can check how the number was reached.

#### How it works

The app pairs an AI language model (Azure OpenAI) with the sales database. Each question goes through five steps:

1. The AI receives the question and a description of the tables (not the sales data itself) and writes a database query.
2. A safety check confirms the query only reads data and cannot change or delete anything.
3. The query runs against a read-only copy of the data, limited to 500 rows and 5 seconds.
4. The AI reads the first rows of the result and writes the short answer.
5. The app shows the answer, chart, table and query together.

If the AI makes a mistake in the query, such as a wrong column name, the error goes back to it once so it can correct itself. Several independent safeguards keep the data read-only, so no single check has to be perfect.

#### Scope and limits

- **Demonstration, not production.** The app shows how the approach works; it is not connected to any real retailer's systems or data.
- **Read-only by design.** It answers questions about past sales. It does not forecast, recommend actions or update any records.
- **Limited data sent to the AI.** The model sees the table layout and, when writing an answer, at most the first 50 result rows.
- **Works offline for demos.** A demo mode answers the five example questions with pre-tested queries, so it runs without an internet or Azure connection. The app switches to it automatically if Azure can't be reached.
- **Answers should be checked.** Showing the query and table with every answer lets users confirm the result before acting on it.
