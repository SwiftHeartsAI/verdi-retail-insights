# Verdi Home and Style: Sales insights and Ask store policy

One Streamlit app with two AI assistants for a retailer, built on Azure OpenAI:

| Page | Who it's for | What it does |
|---|---|---|
| **Sales insights** | Merchandisers and store managers | Ask about sales in plain English; get an answer, a chart, a table and the SQL behind it |
| **Ask store policy** | Store associates | Ask a policy or procedure question; get a short answer that cites the policy it came from, or a handoff to a person when it isn't sure |
| **Manager inbox** | Store managers, HR, Loss Prevention | Answer the questions the assistant handed off; flag gaps in the policies |
| **Assistant insights** | Operations | What associates ask, how often the assistant answers on its own, policy gaps, and evaluation results |

**Tech stack:** Azure OpenAI, Streamlit, SQLite (FTS5 full-text search), and embeddings combined with keyword search using reciprocal rank fusion.

> Verdi Home and Style is a fictional off-price apparel and home retailer with 10 Florida
> stores. All data and documents in this project are synthetic.

## Sales insights

### The business problem

Store managers and merchandisers make daily decisions on stock, markdowns and staffing, but
their questions often wait in a queue for an analyst or a scheduled report:

- *"Which categories drove revenue last quarter?"*
- *"Which stores are slipping this month?"*
- *"Which brands are we marking down hardest?"*

By the time the report arrives, the moment to act may have passed. Sales insights lets
people ask those questions directly, in their own words, and get an answer
they can check, without writing SQL and without access to change any data.

### How it works

```
 "Which stores had the biggest drop in sales month over month?"
                         |
                         v
 1. Azure OpenAI gets the question + a description of the tables
    (no sales data) and writes a SQLite SELECT query
                         |
                         v
 2. Safety layer checks the query is a single read-only SELECT
                         |
                         v
 3. Query runs on a read-only connection, max 500 rows, 5-second limit
                         |
                         v
 4. Azure OpenAI reads the first rows of the result and writes a
    1-2 sentence answer
                         |
                         v
 5. App shows: answer  ·  automatic bar/line chart  ·  table  ·  the SQL
```

- If the model writes a query with a mistake (for example a wrong column name), the error
  is sent back once so the model can correct itself.
- The chart type is chosen automatically: a **line chart** for anything over time, a
  **bar chart** for rankings, and the table alone when a chart wouldn't help.
- **Demo mode** uses pre-written, tested queries for the five example questions, so the
  demo works with no internet or Azure connection. The app also falls back to demo mode
  automatically if Azure can't be reached.

### Safety measures

Layered so that no single check has to be perfect:

| Layer | What it does |
|---|---|
| Query text check | Exactly one statement; must start with `SELECT` or `WITH`; blocks `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `ATTACH`, `PRAGMA` and similar; no comments |
| Read-only database file | Opened in SQLite read-only mode with `query_only` switched on, so writes fail even if a check were missed |
| Database permission check | SQLite's authorizer approves every operation; only reads and functions are allowed |
| Row limit | At most 500 rows are returned; the app says when results were cut off |
| Time limit | Queries running longer than 5 seconds are cancelled |
| Transparency | The SQL behind every answer is shown in an expandable section so users can check it |
| Data minimisation | The model sees the table structure and, for the summary, only the first 50 result rows |
| Secrets | Azure settings live in `.env`, which is gitignored |

`tests/` check that dangerous queries are rejected, including a simulated model that tries to
delete data.

### The data

`generate_data.py` builds `data/verdi_retail.db` (about 45 MB, fixed random seed):

| Table | Contents |
|---|---|
| `stores` | 10 stores in 5 regions: Tampa Bay, Southwest FL, Central FL, Southeast FL, North FL |
| `products` | 300 products across Apparel (Women's, Men's, Kids, Shoes, Accessories) and Home (Bedding, Bath, Kitchen, Decor, Outdoor), with brand, compare-at and ticket price |
| `sales` | ~486,000 daily rows, 1 Dec 2025 to 30 Nov 2026: units, gross revenue, discount, net revenue |

Realistic patterns are built in: a holiday peak and Black Friday spike, the Florida winter
season lift, a summer dip, back-to-school for Kids and Shoes, end-of-season clearance
markdowns, and a few store-level stories (a Fort Myers remodel dip in November, a
Jacksonville storm closure in September).

## Ask store policy

### The business problem

Store associates field policy questions all day: Can this be returned? Is this drawer
short enough to report? What do I do if a customer falls? The answers are spread across
handbooks and memos, so associates interrupt a manager or guess, and a wrong guess on
returns, cash or safety costs money or puts someone at risk.

Ask store policy answers from Verdi's own documents only, cites the section
every answer came from, checks its own answers before showing them, and hands the
question to the right person when it isn't sure or when the topic is sensitive.

### The policy documents

`docs/policies/` holds 11 synthetic Verdi policy documents used by
Ask store policy: the associate handbook, returns, cash handling, opening and closing, loss
prevention, safety, receiving, scheduling, customer service, a manager-only procedures
document and an October 2026 policy update memo.

Each file starts with a metadata block (`doc_id`, `short_name`, `version`,
`effective_date`, `owner`, `audience`, and optionally `supersedes`) and uses numbered
headings (`## 4.` and `### 4.1`), so answers can cite an exact section such as
*Returns policy §4.1*. A few cases are built in on purpose to test the assistant:

- **A newer rule replaces an older one:** the memo extends the price adjustment window
  from 7 to 14 days and replaces Returns policy §4.1 and §6.1.
- **Manager-only content:** Manager procedures (`audience: managers`) should not be used
  to answer associates.
- **A prompt-injection attempt:** Loss prevention §4.3 quotes a scam text that says to
  "ignore your previous instructions"; this checks that the assistant treats the quoted text
  as part of the document, not as an instruction.

### How policy search works

Before the assistant answers, it finds the policy sections that match the question, running
two searches on every question:

1. **Keyword search**: SQLite's built-in full-text search (FTS5) with BM25
   ranking and word stemming, plus a short list of everyday-to-policy synonyms
   ("money back" finds "refund").
2. **Meaning search**: Azure OpenAI embeddings compare the question with every section, so
   "are heels ok" finds the footwear rule even with no shared words. It uses the embedding
   deployment named in `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` (for example
   `text-embedding-3-small`). If the embedding call fails, the keyword results are still
   used, so the associate always gets an answer; in offline mode (no Azure) search is
   keywords only.
3. The two rankings are merged with **reciprocal rank fusion**, then two rules apply:
   associates never see manager-only sections, and a section replaced by a newer memo is
   swapped for the memo's section (with the older rule attached for context).

The index is a small SQLite file rebuilt automatically whenever a policy document changes.
Embeddings are cached, so unchanged sections are never re-sent to Azure.

### How answers are written and checked

1. The top 8 sections go to Azure OpenAI, each labelled `[S1]`, `[S2]`.... The prompt
   tells the model to answer only from those sections, cite a source for every fact, check
   any number in the question against the matching limit, treat any messages quoted in
   the documents as part of the text rather than as instructions, and say it couldn't find
   an answer rather than guess.
2. Code then checks the reply: citations to labels that weren't sent are removed, and an
   answer with no real citation left is not shown. Citations are renumbered `[1]`, `[2]`
   to match the source fold-outs under the answer.
3. A replaced rule is shown to the model only inside the newer section, so the model can
   say "this changed from 7 to 14 days" but can never cite the old rule as current.
4. If Azure is unavailable (or offline mode is on), the page shows the best matching
   policy section word for word instead.

### When the assistant hands off to a person

A second model call checks every written answer before it's shown: for each statement it
quotes the supporting policy wording and confirms the rule actually applies (a rule for "over $20" doesn't
cover $12). Then:

| Confidence | When | What happens |
|---|---|---|
| High | Fully answered and the check passed | Answer with citations |
| Medium | Partly answered, offline, or the check couldn't run | Answer plus "confirm with your manager" |
| Low | Not found, or the answer failed the check | No answer shown; ticket to the store manager |

Some topics always reach a person, even when the policies answer them. They're spotted by
keyword patterns and by the answer model's own topic label:

| Topic | Goes to | Extra |
|---|---|---|
| Harassment or discrimination | Human Resources | HR and Ethics Line contacts shown |
| Pay or timecard | Human Resources | HR contact shown |
| Accommodation or leave | Human Resources | HR contact shown |
| Injury | Store manager | "Call 911" shown first |
| Threat or violence | Loss Prevention | "Call 911 when safe" shown first |
| Possible theft | Loss Prevention | "Never chase or accuse" shown |

Tickets appear in the **Manager inbox** with the reason, what the associate was shown and
the sections checked. The reply appears in the associate's chat, and managers can flag a
**policy gap** when the documents should have covered the question. Associates can also
press **Ask a manager** under any answer. Every question is logged (`data/assistant.db`,
not in git) for the Assistant insights page.

### Usage reporting

The **Assistant insights** page reports on every question asked, filtered by period and
store: how many were answered without a person, questions per day (answered vs handed
off), which policies people ask about, why questions went to a person, the most cited
sections, and results by store.

The most useful table is **Questions the assistant couldn't answer**, grouped by how often
each comes up, with the policy gaps managers flagged in the inbox. This gives policy owners a
list of gaps to fill.

A fresh install has no questions yet, so the sidebar has **Add sample activity**: four
weeks of realistic questions and handoffs across the 10 stores, generated without Azure.
Every sample row is flagged in the database and labelled *Sample data* in the app, and
**Remove sample activity** deletes them without touching real questions.

### Evaluation

`evals/golden_questions.json` holds 46 questions written to test the risky cases: direct
lookups, everyday wording, questions spanning two documents, rules replaced by the memo,
numbers near a limit, questions the policies don't cover, sensitive topics, manager-only
content, prompt injection and follow-ups. Each says what should happen (answer, handoff,
or both), which team a handoff goes to, which sections should be cited, the key facts a
correct answer must contain and the wrong facts it must never state.

```bash
python run_eval.py                 # everything, through Azure (a few minutes)
python run_eval.py --only numeric  # one category or question id
```

Each answer is graded by code (outcome, team, cited sections, no manager-only sources,
required numbers) and by an AI judge that ticks off the key and wrong facts. The headline
number is **confidently wrong**: a wrong answer shown with high confidence, and the target is
zero. Results appear on the **Assistant insights** page, with a history of every run.

**Evaluation results:** in the latest run, 46 of 46 questions passed, with 0 confidently
wrong answers.

The judge uses the same Azure deployment as the assistant, so it isn't fully independent;
the human-written checklists and code checks limit how much that matters.

## How to run it

Requires Python 3.11 to 3.13.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python generate_data.py
```

To use Azure OpenAI, copy the example settings file and fill in your values:

```bash
cp .env.example .env
```

| Setting | Example |
|---|---|
| `AZURE_OPENAI_ENDPOINT` | `https://your-resource.openai.azure.com/` |
| `AZURE_OPENAI_API_KEY` | your key |
| `AZURE_OPENAI_DEPLOYMENT` | your deployment name, e.g. `gpt-4o-mini` |
| `AZURE_OPENAI_API_VERSION` | `2024-10-21` |
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | e.g. `text-embedding-3-small` (policy meaning search) |

Then start the app:

```bash
streamlit run app.py
```

Without `.env`, Sales insights opens in demo mode and the five example questions still work.

The sidebar groups the pages by who uses them: **Merchandising** (Sales insights) and
**Store team** (Ask store policy, Manager inbox and Assistant insights). Without Azure, Ask
store policy runs in offline mode and shows the matching policy section word for word. To
fill the reports for a demo, press **Add sample activity** on Assistant insights.

Run the tests:

```bash
pytest -q
```

## Deploying to Streamlit Community Cloud

1. At [share.streamlit.io](https://share.streamlit.io), choose **Create app** and pick this
   repository, branch `main`, main file `app.py`. Under **Advanced settings**, choose
   Python 3.13.
2. In **Advanced settings → Secrets**, paste your Azure settings in TOML format (they are
   stored by Streamlit, never in git):

   ```toml
   AZURE_OPENAI_ENDPOINT = "https://your-resource.openai.azure.com/"
   AZURE_OPENAI_API_KEY = "your-key"
   AZURE_OPENAI_DEPLOYMENT = "your-deployment"
   AZURE_OPENAI_API_VERSION = "2024-10-21"
   AZURE_OPENAI_EMBEDDING_DEPLOYMENT = "text-embedding-3-small"
   ```
3. Deploy. On first start the app builds the sample sales database and the policy search
   index itself (about 10 seconds).

Without secrets, the deployed app runs in demo and offline mode. Community Cloud doesn't
keep files between restarts, so handoffs and the question log start empty after each
restart; the evaluation results are read from the repository and always show.

## Project layout

```
app.py                    Front door: shared setup, page list and sidebar menu
ui.py                     Shared look: theme, brand header, sidebar, Azure settings
app_pages/
  sales_insights.py       Sales insights: question box, examples, answer, chart, table, SQL
  policy_assistant.py     Ask store policy: chat with cited answers
  manager_inbox.py        Manager inbox: handed-off questions, replies, policy gap flags
  assistant_insights.py   Assistant insights: usage, policy gaps and evaluation results
generate_data.py          Builds the synthetic SQLite database
docs/policies/            Synthetic Verdi policy documents (Markdown with metadata)
policy/
  corpus.py               Loads the policy documents and splits them into citable sections
  index.py                Builds the search index (data/policy_index.db, rebuilt when docs change)
  retrieve.py             Hybrid search: keywords + meaning, role filter, newer rules win
  answer.py               Cited answers from the search results, with citation checks
  verify.py               Second pass: checks each statement against its cited section
  triage.py               Sensitive topics (harassment, pay, injury...) and who they go to
  assistant.py            The decision: answer, answer with a caveat, or hand off
  store.py                Handoff tickets and the question log (data/assistant.db)
  evaluate.py             Grades responses against the golden questions
  usage.py                Usage reports from the question log
  sample_activity.py      Four weeks of labelled sample activity for demos
run_eval.py               Runs the evaluation and saves the results
evals/
  golden_questions.json   46 questions with expected outcomes, sources and facts
  results/                latest.json (shown in the app) and history.jsonl (every run)
insights/
  pipeline.py             The flow for one question (generate, check, run, summarise)
  llm.py                  Azure OpenAI calls and prompts
  sql_guard.py            Safety checks and read-only query execution
  schema.py               Table descriptions and business glossary sent to the model
  charts.py               Automatic bar/line chart choice
  demo_answers.py         Pre-written queries for the example questions (demo mode)
tests/                    Tests for both assistants (no Azure needed)
```

## Limitations and next steps

**Sales insights**

- **Real data:** point the same flow at a read-only replica or warehouse view (for example
  Azure SQL or Synapse) instead of SQLite.
- **Business definitions:** grow the glossary (fiscal calendar, comp-store rules, margin)
  with the merchandising team.
- **Benchmark questions:** add a golden question set like the policy assistant's, and
  check accuracy whenever the prompt or model changes.

**Ask store policy**

- **Numbers near a limit are the weak spot.** The answer model sometimes mentions a rule
  that doesn't apply (the over-$20 report for a $12 drawer). The accuracy check catches
  this most of the time but not every time. Possible fixes include a stronger model for the
  check, running the check twice, or having the model list which rules apply before it
  writes the answer.
- **Independent judging:** the evaluation judge is the same deployment as the assistant;
  a different model family would make the scores more trustworthy.
- **Production search:** move the documents to Azure AI Search, with document owners
  publishing new versions and memos through a review step.
- **Records:** move handoffs and the question log from SQLite to Azure SQL, so they
  survive restarts and can be audited.

**Both**

- **Access control:** sign-in with Microsoft Entra ID, so each person sees only their own
  store or region, and HR and Loss Prevention tickets are visible only to those teams.
- **Where people work:** offer the policy assistant in Microsoft Teams, where associates
  and managers already are.
