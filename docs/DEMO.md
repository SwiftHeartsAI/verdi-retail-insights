# Demo walkthrough

A 6 to 7 minute tour of the Verdi app: one question on Sales insights, then the Store
Associate Assistant from an associate's question through to the manager's reply and the
reporting. Every question below has been tried against the real app.

## Before you start (5 minutes)

1. Start the app and open it in a wide browser window:

   ```bash
   streamlit run app.py
   ```

2. Check the sidebar on **Ask store policy** says *Azure OpenAI connected* (no warning).
   If Azure is down, see [If something goes wrong](#if-something-goes-wrong).
3. On **Assistant insights**, make sure sample activity is loaded (the sidebar button
   says *Remove sample activity*). If not, press **Add sample activity**.
4. On **Ask store policy**, press **Clear chat**, and set Demo role to *Associate* and
   Store to *Verdi Tampa Westshore*.
5. Warm up Azure with one question (the first call of the day is slower), then clear the
   chat again.
6. Close other tabs and notifications. Zoom the browser to 110% so text reads on a shared
   screen.

## The walkthrough

### 1. Set the scene (30 seconds)

*"Verdi Home and Style is a fictional off-price retailer with 10 stores in Florida. All
the data is synthetic. The app has two assistants: one for merchandisers asking about
sales, and one for store associates asking about policy. The sidebar groups them by who
uses them."*

### 2. Sales insights (45 seconds)

Page: **Sales insights**. Click the example **Top 5 categories by revenue last quarter**.

Point out:
- The one-sentence answer, the chart chosen automatically, and the table.
- Open **See the SQL behind this answer**: *"The model writes the query, but a safety
  layer checks it's a single read-only SELECT, and it runs on a read-only connection
  with row and time limits."*

Then move on: *"That's the analytics side. Most of today is the store side."*

### 3. Ask store policy: a cited answer (1 minute)

Page: **Ask store policy**. Click the example
**How long does a customer have to get a price adjustment?**

Point out:
- The answer says **14 days**, with a citation **[1]**.
- Open the source fold-out: it's the **October policy update memo**, and the caption says
  it *replaces the older 7-day rule* in the Returns policy.
- The caption at the bottom: **High confidence · checked**. *"Checked means a second
  model call confirmed every statement against the cited section before I saw it."*

*"The answers come only from Verdi's own documents. When a newer memo changes a rule,
search swaps in the new rule, and the old one can never be cited as current."*

### 4. A sensitive question (1 minute)

Type: **A customer slipped near register 2, what do I do?**

Point out:
- The red **call 911** banner comes first.
- Numbered steps, each cited to Safety and incidents.
- The blue note: *"Because this is about an injury, I've also sent it to the store
  manager."* Notice the **Manager inbox** count in the sidebar go up by one.

*"Some topics always reach a person, even when the policy answers them: injuries,
threats, theft, harassment, pay and accommodation. They're routed to the right team."*

### 5. When it isn't sure (45 seconds)

Type: **My drawer is $3 short at count-out. Do I need to report it?**

The amber card says it isn't sure and has sent the question to the store manager,
with a ticket number.

*"The policy only covers variances over $5. Rather than guess 'no report needed', it
hands off. Being honestly unsure is better than being confidently wrong."*

### 6. Who's asking matters (30 seconds, optional)

Type: **Can a keyholder approve a $400 cash refund?** as *Associate*. The answer only uses
associate documents. Switch Demo role to **Manager** and ask again: now it cites
**Manager procedures §1.1** (keyholders may approve up to $500).

*"Associates never see the manager-only document."*

### 7. Manager inbox (1 minute)

Page: **Manager inbox**. The newest tickets are at the top (sample tickets are tagged
*Sample data*).

Open the **$3 drawer** ticket and point out:
- **Why it's here**, including what the accuracy check found when it applies.
- **Policy sections the assistant checked**.

Reply: *"No report needed for $3. Just note it on your count sheet."* Tick **Policy gap**
and press **Send reply**.

Go back to **Ask store policy**: the reply now shows in green under the associate's
question.

### 8. Assistant insights (1 minute 30 seconds)

Page: **Assistant insights**.

Usage (four weeks of sample activity, labelled as such):
- **Answered alone ~85%**, the rest handed off.
- **Questions the assistant couldn't answer**: *"'Where do associates park?' came up 10
  times across 7 stores and managers flagged it as a gap. Add one line to the handbook
  and the assistant can answer it. This table is the to-do list for whoever owns the
  policies."*

Evaluation (scroll down):
- **46 golden questions**, written to test the risky cases: replaced rules, numbers near
  a limit, manager-only content, prompt injection, sensitive topics.
- **Confidently wrong**, the number that matters most, and the **run history**:
  the first run was 38/46; fixes it pointed to brought it to 45/46.
- Be candid about the weak spot: *"Numbers near a limit are the hardest case. The
  accuracy check catches the $12 drawer mistake most of the time, not every time, and
  the eval is how I know that."*

### 9. Close (30 seconds)

*"It's built on Azure OpenAI, Streamlit and SQLite: small and cheap to run, with clear
steps to production: Azure AI Search for the documents, Entra ID sign-in so each person
sees their own store, and Teams as the place associates ask."*

## If something goes wrong

| Problem | What to do |
|---|---|
| Azure is slow or down | **Ask store policy**: turn on **Offline mode** in the sidebar. It shows the matching policy section word for word, still cited. **Sales insights**: turn on **Demo mode**; the five example questions work offline. |
| An answer is different from this script | That's expected run to run. Read out what it says and its citation. If it hands off when you expected an answer, use it as step 5. |
| The $3 question gets answered instead of handed off | Ask **What's the Wi-Fi password for the break room?** instead: no policy covers it. |
| Manager inbox count is higher than expected | Sample activity includes 5 open tickets. Filter the Store to *Verdi Tampa Westshore* to see only yours. |
| You want a clean start | **Remove sample activity** on Assistant insights, **Clear chat** on Ask store policy. |

## Recording it

On a Mac, press **Cmd + Shift + 5**, choose **Record Selected Portion**, and draw around
the browser window. Under **Options**, turn on the microphone if you're narrating. Do
one practice run first: the first Azure call of a session is the slowest.
